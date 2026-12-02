import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sqlite3
from urllib.parse import parse_qs, urlsplit

from drawing.importer import seed_demo_drawing
from drawing.store import Conflict, DrawingStore, transaction
from hold.client import StationGateway, StationUnavailable
from hold.service import HoldConflict, HoldInput
from hold.store import HoldProofStore
from inspection.observations import ObservationStore
from junctions.history import JunctionStore
from specimens.archive import SampleArchive
from web.editor import show_editor, submit_edit, submit_import, submit_merge
from web.holdproof import (open_attempt as hold_open, open_form as hold_open_form,
                           show_attempt as hold_attempt, show_receipt_html, show_receipt_json,
                           show_status_json, submit_cancel, submit_issue as hold_issue,
                           submit_station)
from web.inspection import show_inspection, submit_observation
from web.proofing import show_proof, submit_confirmation
from web.specimen import show_sample, submit_issue
from web.views import page, text


GET_ROUTES = {'/': show_editor, '/drawing': show_editor, '/inspect': show_inspection,
              '/proof': show_proof, '/sample': show_sample,
              '/hold-proof': hold_attempt, '/hold-proof/status.json': show_status_json,
              '/hold-proof/receipt': show_receipt_html, '/hold-proof/receipt.json': show_receipt_json,
              '/hold-proof/open': hold_open_form}
POST_ROUTES = {'/import': submit_import, '/edit': submit_edit, '/merge': submit_merge,
               '/observe': submit_observation, '/confirm': submit_confirmation, '/issue': submit_issue,
               '/hold-proof/open': hold_open, '/hold-proof/cancel': submit_cancel,
               '/hold-proof/issue': hold_issue, '/hold-proof/station': submit_station}

JSON_ROUTES = {'/hold-proof/status.json', '/hold-proof/receipt.json'}


class JsonResponse:
    def __init__(self, payload, status=200):
        self.status = status
        self.body = json.dumps(payload, ensure_ascii=False, indent=2)
        self.media = 'application/json'


# 测试可替换此网关；生产运行时由 HOLD_CLAMP_URL / HOLD_WALK_URL 动态解析。
HOLD_GATEWAY = StationGateway()


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(path, *, seed=True):
    with closing(connect(path)) as db, transaction(db):
        for store in (DrawingStore(db), ObservationStore(db), JunctionStore(db), SampleArchive(db),
                      HoldProofStore(db)):
            store.initialize()
        if seed:
            seed_demo_drawing(db)


def dispatch_request(db, method, path, fields):
    routes = GET_ROUTES if method == 'GET' else POST_ROUTES
    handler = routes.get(path)
    if handler is None:
        return page('未找到', '<p>没有这个页面或办理入口。</p>', 404)
    try:
        # A proof GET saves its offered options. All other GETs use one read snapshot.
        with transaction(db, write=method == 'POST' or path == '/proof'):
            result = handler(db, fields)
        if path in JSON_ROUTES:
            return JsonResponse(result)
        return result
    except Conflict as error:
        return _error_response(path, 409, '当前无法办理', error)
    except HoldConflict as error:
        return _error_response(path, 409, '当前无法办理', error)
    except LookupError as error:
        return _error_response(path, 404, '未找到', error)
    except (ValueError, HoldInput) as error:
        return _error_response(path, 422, '输入无法办理', error)
    except StationUnavailable as error:
        return _error_response(path, 503, '台端暂不可达', error)


def _error_response(path, status, title, error):
    if path in JSON_ROUTES:
        return JsonResponse({'error': str(error), 'status': status}, status=status)
    return page(title, f'<p>{text(error)}</p>', status)


def parse_fields(encoded):
    grouped = parse_qs(encoded, keep_blank_values=True, encoding='utf-8', errors='strict')
    if any(len(values) != 1 for values in grouped.values()):
        raise ValueError('同一表单字段只能出现一次')
    return {name: values[0] for name, values in grouped.items()}


class WorkbenchHandler(BaseHTTPRequestHandler):
    def respond(self, result):
        body = result.body.encode('utf-8')
        media = getattr(result, 'media', 'text/html')
        self.send_response(result.status)
        self.send_header('Content-Type', f'{media}; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def handle_page(self, method):
        try:
            target = urlsplit(self.path)
            if method == 'POST':
                if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                    self.respond(page('不支持的表单格式', '<p>请使用 URL 编码表单。</p>', 415))
                    return
                length = int(self.headers.get('Content-Length', '0'))
                if length < 0:
                    raise ValueError('无效的请求长度')
                fields = parse_fields(self.rfile.read(length).decode('utf-8'))
            else:
                fields = parse_fields(target.query)
        except ValueError as error:
            self.respond(page('输入无法办理', f'<p>{text(error)}</p>', 422))
            return
        with closing(connect(self.server.database)) as db:
            result = dispatch_request(db, method, target.path, fields)
        self.respond(result)

    def do_GET(self):
        self.handle_page('GET')

    def do_POST(self):
        self.handle_page('POST')

    def log_message(self, format, *args):
        # The workbench operates locally and leaves request results on the page.
        return


def open_server(path, port):
    server = ThreadingHTTPServer(('127.0.0.1', port), WorkbenchHandler)
    server.database = path
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description='榆桥触读展图工作台')
    parser.add_argument('--db', default='workbench.sqlite3')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--no-seed', action='store_true')
    parser.add_argument('--demo', action='store_true')
    args = parser.parse_args(argv)
    if args.demo:
        from web.demo import run_demo
        run_demo(initialize_database, connect, dispatch_request)
        return
    initialize_database(args.db, seed=not args.no_seed)
    with open_server(args.db, args.port) as server:
        print(f'榆桥触读展图工作台 http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
