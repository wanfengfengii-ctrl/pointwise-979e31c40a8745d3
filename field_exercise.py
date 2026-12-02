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
    else:
        exercise(check_fault=False)


if __name__ == "__main__":
    main()
