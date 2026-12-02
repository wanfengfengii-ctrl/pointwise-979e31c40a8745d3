import json
from pathlib import Path

from drawing.leads import Lead
from drawing.nodes import Node
from drawing.revisions import NamedRoute, build_revision
from drawing.store import Conflict, DrawingStore, transaction
from junctions.history import JunctionStore


DEMO_DRAWING = 'gallery'
DEMO_FILE = Path(__file__).resolve().parent.parent / 'samples' / 'gallery.json'


def object_record(value, label):
    if not isinstance(value, dict):
        raise ValueError(f'{label}须为 JSON 对象')
    return value


def sequence_record(value, label):
    if not isinstance(value, list):
        raise ValueError(f'{label}须为 JSON 数组')
    return value


def route_from_input(record):
    record = object_record(record, '路线')
    leads = sequence_record(record.get('leads'), '路线引线清单')
    return NamedRoute(record.get('id'), record.get('name'), record.get('start'), tuple(leads))


def parse_drawing(drawing, document, number=1):
    payload = object_record(json.loads(document) if isinstance(document, str) else document, '展图')
    nodes = []
    for record in sequence_record(payload.get('nodes'), '接点清单'):
        record = object_record(record, '接点')
        nodes.append(Node(record.get('id'), record.get('name')))
    leads = []
    for record in sequence_record(payload.get('leads'), '引线清单'):
        record = object_record(record, '引线')
        leads.append(Lead(record.get('id'), record.get('name'), record.get('start'), record.get('end'), number))
    routes = [route_from_input(record) for record in sequence_record(payload.get('routes', []), '路线清单')]
    return build_revision(drawing, number, payload.get('title'), nodes, leads, routes, '导入清单')


def import_drawing(db, drawing, document, base=None):
    revision = parse_drawing(drawing, document, (base or 0) + 1)
    with transaction(db):
        if JunctionStore(db).active_change(drawing) is not None:
            raise Conflict('暂并在办，结清后可重新导入整图')
        return DrawingStore(db).save_revision(revision, base)


def seed_demo_drawing(db):
    with transaction(db):
        store = DrawingStore(db)
        if store.current_number(DEMO_DRAWING) is not None:
            return store.current(DEMO_DRAWING)
        document = DEMO_FILE.read_text(encoding='utf-8')
        return import_drawing(db, DEMO_DRAWING, document)
