import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Event, Lock
from urllib.parse import urlsplit

from drawing.store import Conflict, transaction
from web.server import connect, parse_fields
from web.views import form, hidden, input_field, page, required, text


ACTIONS = {"clamp": ("grip", "release"), "walk": ("start", "finish")}
TITLES = {"clamp": "夹台实况", "walk": "校样桌实况"}
BUTTONS = {"grip": "实夹", "release": "实解", "start": "实际起步", "finish": "实际完成"}


def initialize(db, role):
    with transaction(db):
        db.execute("CREATE TABLE IF NOT EXISTS station_role (slot INTEGER PRIMARY KEY CHECK (slot = 1), role TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO station_role VALUES (1, ?)", (role,))
        if db.execute("SELECT role FROM station_role WHERE slot = 1").fetchone() != (role,):
            raise ValueError("该数据库已属于另一台端")
        db.execute("""CREATE TABLE IF NOT EXISTS station_event (
            seq INTEGER PRIMARY KEY, operation TEXT NOT NULL UNIQUE,
            action TEXT NOT NULL, subject TEXT NOT NULL, opening INTEGER REFERENCES station_event(seq))""")


def event(row):
    seq, operation, action, subject, opening = row
    return {"seq": seq, "operation": operation, "action": action,
            "subject": subject, "cycle": seq if opening is None else opening}


def state(db, role):
    rows = [event(row) for row in db.execute(
        "SELECT seq, operation, action, subject, opening FROM station_event ORDER BY seq")]
    active = rows[-1] if rows and rows[-1]["action"] == ACTIONS[role][0] else None
    return {"role": role, "active": active, "events": rows}


def record(db, role, fields):
    operation, action, subject = (required(fields, key) for key in ("operation", "action", "subject"))
    opening_action, closing_action = ACTIONS[role]
    if action not in (opening_action, closing_action):
        raise ValueError("本台不办理此动作")
    with transaction(db):
        previous = db.execute("SELECT seq, operation, action, subject, opening FROM station_event WHERE operation = ?",
                              (operation,)).fetchone()
        if previous is not None:
            if previous[2:4] != (action, subject):
                raise Conflict("原操作号的动作或对象不同")
            return event(previous)
        active = state(db, role)["active"]
        if action == opening_action and active is not None:
            raise Conflict("本台已有未结束实况")
        if action == closing_action and (active is None or active["subject"] != subject):
            raise Conflict("当前实况与所报对象不同")
        opening = active["seq"] if active is not None else None
        seq = db.execute("INSERT INTO station_event (operation, action, subject, opening) VALUES (?, ?, ?, ?)",
                         (operation, action, subject, opening)).lastrowid
        return event((seq, operation, action, subject, opening))


class ReplyGate:
    def __init__(self, matches, *, stage="reply", drop=False):
        self.matches = matches
        self.stage = stage
        self.drop = drop
        self.arrived = Event()
        self.resume = Event()
        self.lock = Lock()

    def hold(self, stage, method, path, fields):
        if stage != self.stage or not self.matches(method, path, fields):
            return False
        with self.lock:
            if self.arrived.is_set():
                return False
            self.arrived.set()
        if not self.resume.wait(8):
            raise TimeoutError("台端演练闸门未释放")
        return self.drop


def station_page(role, snapshot, message="", status=200):
    active = snapshot["active"]
    caption = "当前无在办实况"
    if active is not None:
        caption = "当前 %s %s，任次 %d" % (BUTTONS[active["action"]], active["subject"], active["cycle"])
    controls = "".join(form("/record", hidden("action", action) + input_field("operation", "操作号")
                            + input_field("subject", "现场对象") + f"<button>{BUTTONS[action]}</button>")
                       for action in ACTIONS[role])
    events = text(json.dumps(snapshot["events"], ensure_ascii=False, indent=2))
    return page(TITLES[role], f"<p>{text(caption)}</p><p>{text(message)}</p>{controls}<pre>{events}</pre>", status)


class StationHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def send_document(self, status, media, body):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", media + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def interrupted(self, stage, path, fields):
        gate = self.server.gate
        if gate is not None and gate.hold(stage, self.command, path, fields):
            self.close_connection = True
            return True
        return False

    def handle_station(self):
        role, path = self.server.role, urlsplit(self.path).path
        fields, message, status = {}, "", 200
        with closing(connect(self.server.database)) as db:
            try:
                if self.command == "POST" and path == "/record":
                    if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                        raise ValueError("请使用台端表单提交")
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= 65536:
                        raise ValueError("表单长度无效")
                    fields = parse_fields(self.rfile.read(length).decode("utf-8"))
                    if self.interrupted("request", path, fields):
                        return
                    receipt = record(db, role, fields)
                    message = "实记 #%d，任次 %d" % (receipt["seq"], receipt["cycle"])
                elif self.command != "GET" or path not in ("/", "/state"):
                    status, message = 404, "没有此台端入口"
            except Conflict as error:
                status, message = 409, str(error)
            except ValueError as error:
                status, message = 422, str(error)
            snapshot = state(db, role)
        if self.interrupted("reply", path, fields):
            return
        if path == "/state" and status == 200:
            self.send_document(200, "application/json", json.dumps(snapshot, ensure_ascii=False))
        else:
            result = station_page(role, snapshot, message, status)
            self.send_document(result.status, "text/html", result.body)

    do_GET = handle_station
    do_POST = handle_station


def open_station(role, database, port, *, gate=None):
    if role not in ACTIONS:
        raise ValueError("未知台端")
    with closing(connect(database)) as db:
        initialize(db, role)
    server = ThreadingHTTPServer(("127.0.0.1", port), StationHandler)
    server.role, server.database, server.gate = role, database, gate
    return server


def main():
    parser = argparse.ArgumentParser(description="现场联测练习台")
    parser.add_argument("role", choices=tuple(ACTIONS))
    parser.add_argument("--db", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    with open_station(args.role, args.db, args.port) as server:
        print(f"{TITLES[args.role]} http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
