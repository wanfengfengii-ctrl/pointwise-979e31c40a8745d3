import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sqlite3
from urllib.parse import parse_qs, urlsplit

from drawing.importer import seed_demo_drawing
from drawing.store import Conflict, DrawingStore, transaction
from inspection.observations import ObservationStore
from junctions.history import JunctionStore
from specimens.archive import SampleArchive
from web.editor import show_editor, submit_edit, submit_import, submit_merge
from web.inspection import show_inspection, submit_observation
from web.proofing import show_proof, submit_confirmation
from web.specimen import show_sample, submit_issue
from web.views import page, text


GET_ROUTES = {'/': show_editor, '/drawing': show_editor, '/inspect': show_inspection,
              '/proof': show_proof, '/sample': show_sample}
POST_ROUTES = {'/import': submit_import, '/edit': submit_edit, '/merge': submit_merge,
               '/observe': submit_observation, '/confirm': submit_confirmation, '/issue': submit_issue}


def connect(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(path, *, seed=True):
    with closing(connect(path)) as db, transaction(db):
        for store in (DrawingStore(db), ObservationStore(db), JunctionStore(db), SampleArchive(db)):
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
            return handler(db, fields)
    except Conflict as error:
        return page('当前无法办理', f'<p>{text(error)}</p>', 409)
    except LookupError as error:
        return page('未找到', f'<p>{text(error)}</p>', 404)
    except ValueError as error:
        return page('输入无法办理', f'<p>{text(error)}</p>', 422)


def parse_fields(encoded):
    grouped = parse_qs(encoded, keep_blank_values=True, encoding='utf-8', errors='strict')
    if any(len(values) != 1 for values in grouped.values()):
        raise ValueError('同一表单字段只能出现一次')
    return {name: values[0] for name, values in grouped.items()}


class WorkbenchHandler(BaseHTTPRequestHandler):
    def respond(self, result):
        body = result.body.encode('utf-8')
        self.send_response(result.status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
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
