import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from http.client import RemoteDisconnected
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from field_stations import ACTIONS, ReplyGate, open_station
from inspection.routes import trace_route
from junctions.history import JunctionStore
from specimens.archive import SampleArchive
from tests.fixtures import Browser, Forms
from web.server import connect, initialize_database, main as start_workbench, open_server


@contextmanager
def serving(server):
    with server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield Browser(server.server_port)
        finally:
            server.shutdown()
            thread.join()


def expect(reply, status):
    if reply.status != status:
        raise AssertionError(f"预期 HTTP {status}，实际 {reply.status}：{reply.body}")
    return reply.body


def originals(path):
    initialize_database(path)
    with serving(open_server(path, 0)) as hall:
        expect(hall.post("/merge", {"drawing": "gallery", "base": 1, "left": "A", "right": "B",
                                   "junction": "J", "name": "联测原样校样"}), 201)
        with closing(connect(path)) as db:
            change = JunctionStore(db).active_change("gallery").number
        proof = expect(hall.get("/proof", drawing="gallery", change=change), 200)
        confirmation, = (item for item in Forms(proof).forms if item.action == "/confirm")
        expect(hall.post("/confirm", confirmation.payload(0, "issue")), 201)
        with closing(connect(path)) as db:
            first = SampleArchive(db).find(1)
        expect(hall.post("/issue", {"drawing": "gallery", "revision": first.revision.number,
                                   "confirmation": first.confirmation.number, "source": "同版对照原样"}), 201)
        pages = tuple(expect(hall.get("/sample", number=number), 200) for number in (1, 2))
        assert all(f'data-number="{number}"' in body for number, body in enumerate(pages, 1))
        route = trace_route(first.revision, first.revision.route_map()["r-c"])
        assert route.gap is None and [(step.start, step.end) for step in route.steps] == [("X", "A"), ("A", "Z")]
        return pages


def snapshot(browser):
    return json.loads(expect(browser.get("/state"), 200))


def act(browser, operation, action, subject, *, status=200):
    return expect(browser.post("/record", {"operation": operation, "action": action, "subject": subject}), status)


def local_histories(folder, *, release_during_walk):
    with (
        serving(open_station("clamp", folder / "clamp.db", 0)) as clamp,
        serving(open_station("walk", folder / "walk.db", 0)) as walk,
    ):
        assert 'action="/record"' in expect(clamp.get("/"), 200)
        assert 'action="/record"' in expect(walk.get("/"), 200)
        endpoint, route = "1:c[0]", "1:r-c"
        act(clamp, "c1", "grip", endpoint)
        if release_during_walk:
            act(walk, "w1", "start", route)
        act(clamp, "c2", "release", endpoint)
        act(clamp, "c3", "grip", endpoint)
        if not release_during_walk:
            act(walk, "w1", "start", route)
        act(walk, "w2", "finish", route)
        result = snapshot(clamp), snapshot(walk)
    with serving(open_station("clamp", folder / "clamp.db", 0)) as reopened:
        assert snapshot(reopened) == result[0]
    return result


def fault_round(path):
    gate = ReplyGate(lambda method, route, fields: fields.get("operation") == "w2", drop=True)
    with serving(open_station("walk", path, 0, gate=gate)) as walk:
        subject = "1:r-c"
        act(walk, "w1", "start", subject)
        with ThreadPoolExecutor(max_workers=1) as queue:
            response = queue.submit(act, walk, "w2", "finish", subject)
            try:
                assert gate.arrived.wait(3), "未截住校样桌回件"
                committed = snapshot(walk)
                assert committed["active"] is None
                assert [item["action"] for item in committed["events"]] == ["start", "finish"]
            finally:
                gate.resume.set()
            try:
                response.result(timeout=5)
            except RemoteDisconnected:
                pass
            else:
                raise AssertionError("回件应当失答")
    with serving(open_station("walk", path, 0)) as walk:
        assert "实记 #2，任次 1" in act(walk, "w2", "finish", subject)
        act(walk, "w2", "finish", "2:r-c", status=409)
        assert snapshot(walk) == committed


def exercise(*, check_fault):
    with TemporaryDirectory(prefix="tactile-hold-") as directory:
        root = Path(directory)
        originals(root / "hall.db")
        print("普通试样 #1、#2 已签出并从网页领回。扶边路线 X → A → Z。", flush=True)
        before, during = root / "before", root / "during"
        before.mkdir()
        during.mkdir()
        early = local_histories(before, release_during_walk=False)
        broken = local_histories(during, release_during_walk=True)
        assert early == broken, "两种时序应留下相同的台端本地实况"
        assert [item["cycle"] for item in early[0]["events"]] == [1, 1, 3]
        assert [item["cycle"] for item in early[1]["events"]] == [1, 1]
        print("起步前换夹及走线中换夹的台端实记相同。", flush=True)
        print(json.dumps({item["role"]: item["events"] for item in early}, ensure_ascii=False), flush=True)
        if check_fault:
            fault_round(root / "lost.db")
            print("校样桌完成已落库，截失回件后按原号重投仍为同一实记。", flush=True)


def _station_form(page_body, action):
    from tests.fixtures import Forms
    forms = [item for item in Forms(page_body).forms
             if item.action == "/hold-proof/station" and item.hidden.get("action") == action]
    assert len(forms) == 1, page_body
    return forms[0]


def _station_step(browser, page_body, action, operation):
    form = _station_form(page_body, action)
    reply = browser.post(form.action, dict(form.hidden, operation=operation))
    expect(reply, 201)
    return reply.body


def hold_proof_demo():
    """通过馆台网页端到端演练：可签一趟、中断一趟、取消另开一趟。"""
    import web.server as server_module
    from hold.client import StationClient, StationGateway
    from web.server import open_server

    with TemporaryDirectory(prefix="tactile-hold-web-") as directory:
        root = Path(directory)
        originals(root / "hall.db")
        with (
            serving(open_station("clamp", root / "clamp.db", 0)) as clamp,
            serving(open_station("walk", root / "walk.db", 0)) as walk,
        ):
            gateway = StationGateway(StationClient(clamp.base), StationClient(walk.base))
            previous = server_module.HOLD_GATEWAY
            server_module.HOLD_GATEWAY = gateway
            try:
                with serving(open_server(root / "hall.db", 0)) as hall:
                    body = expect(hall.post("/hold-proof/open", {
                        "sample": "1", "lead": "c", "side": "0", "route": "r-c"}), 201)
                    page = body
                    for action, operation in (("grip", "c1"), ("release", "c2"), ("grip", "c3"),
                                              ("start", "w1"), ("finish", "w2")):
                        page = _station_step(hall, page, action, operation)
                    data = json.loads(expect(hall.get("/hold-proof/status.json", attempt=1), 200))
                    assert data["status"] == "eligible", data
                    receipt_page = expect(hall.post("/hold-proof/issue", {"attempt": 1}), 201)
                    receipt = json.loads(expect(hall.get("/hold-proof/receipt.json", number=1), 200))
                    assert receipt["clamp"]["cycle"] == 3 and receipt["walk"]["cycle"] == 1
                    print(f"联测 #1 可签，签页 #{receipt['number']}：实夹任次 3 覆盖实走任次 1 全程。", flush=True)
                    print("整程依据 " + json.dumps(receipt["evidence"]["route_trace"], ensure_ascii=False),
                          flush=True)
                    assert 'data-number="1"' in receipt_page

                    # 另一张原样：走线中实解后同位重夹，证中断、拒签。
                    # 先经夹台原始入口实解第一趟仍在办的实夹（对象属于试样 #1）。
                    expect(clamp.post("/record", {"operation": "c4", "action": "release",
                                                  "subject": "1:c[0]"}), 200)
                    expect(hall.post("/hold-proof/open", {
                        "sample": "2", "lead": "c", "side": "0", "route": "r-c"}), 201)
                    page = expect(hall.get("/hold-proof", attempt=2), 200)
                    for action, operation in (("grip", "d1"), ("start", "x1"), ("release", "d2"),
                                              ("grip", "d3"), ("finish", "x2")):
                        page = _station_step(hall, page, action, operation)
                    broken = json.loads(expect(hall.get("/hold-proof/status.json", attempt=2), 200))
                    assert broken["status"] == "interrupted", broken
                    refused = hall.post("/hold-proof/issue", {"attempt": 2})
                    expect(refused, 409)
                    print("联测 #2 走线中实解后同位重夹，已证中断，签发返回 409 且不出件。", flush=True)

                    # 取消后另开，迟到旧件不改变新尝试资格。
                    expect(hall.post("/hold-proof/cancel", {"attempt": 2}), 201)
                    expect(hall.post("/hold-proof/open", {
                        "sample": "2", "lead": "c", "side": "0", "route": "r-c"}), 201)
                    fresh = json.loads(expect(hall.get("/hold-proof/status.json", attempt=3), 200))
                    assert fresh["status"] == "waiting", fresh
                    print("联测 #2 取消后另开为 #3，迟到旧实据不改变资格，仍为待核。", flush=True)
            finally:
                server_module.HOLD_GATEWAY = previous


def start(host, port):
    if host != "127.0.0.1":
        raise ValueError("工作台仅监听 127.0.0.1")
    with ExitStack() as stack:
        for role in ACTIONS:
            env_name = f"HOLD_{role.upper()}_URL"
            if not os.environ.get(env_name):
                browser = stack.enter_context(serving(open_station(role, Path(f"hold-{role}.sqlite3"), 0)))
                os.environ[env_name] = browser.base
            print(f"{env_name}={os.environ[env_name]}", flush=True)
        start_workbench(["--port", str(port)])


def main():
    parser = argparse.ArgumentParser(description="触读联测练习入口")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify")
    commands.add_parser("demo")
    launch = commands.add_parser("start")
    launch.add_argument("host")
    launch.add_argument("port", type=int)
    args = parser.parse_args()
    if args.command == "start":
        start(args.host, args.port)
    elif args.command == "verify":
        subprocess.run([sys.executable, "-B", "check_project.py"], check=True)
        exercise(check_fault=True)
        hold_proof_demo()
    else:
        exercise(check_fault=False)
        hold_proof_demo()


if __name__ == "__main__":
    main()
