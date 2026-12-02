from contextlib import closing
from dataclasses import dataclass, field
from html.parser import HTMLParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from drawing.store import DrawingStore
from junctions.history import JunctionStore
from specimens.archive import SampleArchive
from web.server import connect, initialize_database, open_server


SAMPLES = Path(__file__).resolve().parent.parent / 'samples'


@dataclass
class BrowserForm:
    action: str
    hidden: dict = field(default_factory=dict)
    choices: list = field(default_factory=list)
    buttons: dict = field(default_factory=dict)

    def payload(self, index, mode):
        return dict(self.hidden, choice=self.choices[index], mode=self.buttons[mode])


class Forms(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.forms = []
        self.current = None
        self.feed(document)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            self.current = BrowserForm(attrs.get('action'))
            self.forms.append(self.current)
        if self.current is None:
            return
        if tag == 'input' and attrs.get('type') == 'hidden':
            self.current.hidden[attrs['name']] = attrs.get('value', '')
        if tag == 'input' and attrs.get('type') == 'radio' and attrs.get('name') == 'choice':
            self.current.choices.append(attrs['value'])
        if tag == 'button' and 'name' in attrs:
            self.current.buttons[attrs.get('value')] = attrs.get('value')

    def handle_endtag(self, tag):
        if tag == 'form':
            self.current = None


@dataclass(frozen=True)
class Reply:
    status: int
    body: str


class Browser:
    def __init__(self, port):
        self.base = f'http://127.0.0.1:{port}'

    def request(self, request):
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with closing(response):
            return Reply(response.status, response.read().decode('utf-8'))

    def get(self, path, **fields):
        query = '?' + urlencode(fields) if fields else ''
        return self.request(self.base + path + query)

    def post(self, path, fields):
        content = urlencode(fields).encode('ascii')
        headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        return self.request(Request(self.base + path, content, headers))


def simple_choices(form):
    return [{f'{lead}[{side}]': node for lead, side, born, node in json.loads(choice)} for choice in form.choices]


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory(prefix='tactile-test-')
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'workbench.sqlite3'
        self.server = None
        self.addCleanup(self.stop)
        self.start()

    def start(self):
        initialize_database(self.path)
        self.server = open_server(self.path, 0)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()
        self.browser = Browser(self.server.server_port)
        self.other = Browser(self.server.server_port)

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=5)
            self.server = None

    def restart(self):
        self.stop()
        self.start()

    def db(self):
        return closing(connect(self.path))

    def current(self, drawing):
        with self.db() as db:
            return DrawingStore(db).current(drawing)

    def active(self, drawing):
        with self.db() as db:
            return JunctionStore(db).active_change(drawing)

    def state(self, drawing):
        with self.db() as db:
            store = DrawingStore(db)
            versions = store.revision_numbers(drawing)
            revisions = tuple(store.get_revision(drawing, number) for number in versions)
            confirmed = tuple(row[0] for row in db.execute(
                'SELECT id FROM junction_confirmations WHERE drawing = ? ORDER BY id', (drawing,)))
            return (store.current_number(drawing), revisions, JunctionStore(db).active_change(drawing),
                    confirmed, SampleArchive(db).numbers_for_drawing(drawing))

    def import_sample(self, drawing, filename='gallery.json'):
        document = (SAMPLES / filename).read_text(encoding='utf-8')
        result = self.browser.post('/import', {'drawing': drawing, 'document': document})
        self.assertEqual(result.status, 201, result.body)
        return result

    def edit(self, drawing, command, browser=None, base=None):
        browser = browser or self.browser
        base = self.current(drawing).number if base is None else base
        result = browser.post('/edit', {'drawing': drawing, 'base': base, 'command': json.dumps(command)})
        self.assertEqual(result.status, 201, result.body)
        return result

    def merge(self, drawing):
        result = self.browser.post('/merge', {'drawing': drawing, 'base': self.current(drawing).number,
                                             'left': 'A', 'right': 'B', 'junction': 'J', 'name': '试排接处'})
        self.assertEqual(result.status, 201, result.body)
        return self.active(drawing).number

    def observe(self, drawing, route, at, left, right, relation, source, browser=None):
        browser = browser or self.browser
        data = {'drawing': drawing, 'revision': self.current(drawing).number, 'route': route, 'at': at,
                'left': json.dumps(left), 'right': json.dumps(right), 'relation': relation, 'source': source}
        result = browser.post('/observe', data)
        self.assertEqual(result.status, 201, result.body)
        return result

    def proof_form(self, drawing, change):
        result = self.browser.get('/proof', drawing=drawing, change=change)
        self.assertEqual(result.status, 200, result.body)
        return self.form_at(result, '/confirm')

    def form_at(self, reply, action):
        matches = [form for form in Forms(reply.body).forms if form.action == action]
        self.assertEqual(len(matches), 1, reply.body)
        return matches[0]

    def prepare(self, drawing, relation='different'):
        self.import_sample(drawing)
        change = self.merge(drawing)
        self.edit(drawing, {'op': 'add_lead', 'id': 'p', 'name': '引线 p', 'start': 'J', 'end': 'X'})
        self.edit(drawing, {'op': 'add_lead', 'id': 'q', 'name': '引线 q', 'start': 'J', 'end': 'Y'})
        self.edit(drawing, {'op': 'put_route', 'id': 'p-q', 'name': '两条新引线', 'start': 'X', 'leads': ['p', 'q']})
        self.edit(drawing, {'op': 'put_route', 'id': 'p-r', 'name': '新旧引线', 'start': 'X', 'leads': ['p', 'r']})
        if relation is not None:
            self.observe(drawing, 'p-q', 'J', ['p', 0], ['q', 0], relation, '两线核校')
        return change

    def issue(self, drawing, revision, confirmation=None, source='制作台签发'):
        fields = {'drawing': drawing, 'revision': revision, 'source': source}
        if confirmation is not None:
            fields['confirmation'] = confirmation
        return self.browser.post('/issue', fields)
