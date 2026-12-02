from dataclasses import dataclass, replace
import json

from drawing.importer import object_record, route_from_input
from drawing.leads import Lead, replace_lead_end
from drawing.nodes import Node, required_text
from drawing.revisions import build_revision
from drawing.store import Conflict, DrawingStore, transaction
from junctions.history import JunctionStore


@dataclass(frozen=True)
class DrawingEdit:
    op: str
    fields: dict

    @classmethod
    def from_json(cls, document):
        record = object_record(json.loads(document), '编辑命令')
        return cls(required_text(record.get('op'), '编辑操作'), record)


def known(index, key, label):
    required_text(key, label)
    if key not in index:
        raise ValueError(f'未知{label} {key}')
    return index[key]


def available(index, key, label):
    required_text(key, label)
    if key in index:
        raise ValueError(f'{label}重号 {key}')


def apply_edit(revision, edit):
    nodes, leads, routes = revision.node_map(), revision.lead_map(), revision.route_map()
    title = revision.title
    op, values = edit.op, edit.fields
    key = values.get('id')
    number = revision.number + 1
    if op == 'title':
        title = values.get('title')
    elif op == 'add_node':
        available(nodes, key, '接点号')
        nodes[key] = Node(key, values.get('name'))
    elif op == 'rename_node':
        nodes[key] = replace(known(nodes, key, '接点号'), name=values.get('name'))
    elif op == 'remove_node':
        del nodes[known(nodes, key, '接点号').id]
    elif op == 'add_lead':
        available(leads, key, '引线号')
        leads[key] = Lead(key, values.get('name'), values.get('start'), values.get('end'), number)
    elif op == 'remove_lead':
        del leads[known(leads, key, '引线号').id]
    elif op == 'move_end':
        lead = known(leads, key, '引线号')
        leads[key] = replace_lead_end(lead, lead.ref(values.get('side')), values.get('node'))
    elif op == 'put_route':
        route = route_from_input(values)
        routes[route.id] = route
    elif op == 'remove_route':
        del routes[known(routes, key, '路线号').id]
    else:
        raise ValueError(f'未知编辑操作 {op}')
    source = f'编辑 {op}' if key is None else f'编辑 {op} {key}'
    return build_revision(revision.drawing, number, title, nodes.values(), leads.values(), routes.values(), source)


def edit_drawing(db, drawing, base, edit):
    with transaction(db):
        store = DrawingStore(db)
        current = store.current(drawing)
        if base != current.number:
            raise Conflict(f'编辑基础版 {base} 已失效，现版为 {current.number}')
        change = JunctionStore(db).active_change(drawing)
        key = edit.fields.get('id')
        if change is not None:
            if edit.op == 'add_node' and key in tuple(node.id for node in change.originals):
                raise Conflict(f'原接点号 {key} 已为撤并保留')
            if edit.op == 'remove_node' and key == change.junction:
                raise Conflict(f'暂并接点 {key} 须保留到撤并')
        return store.save_revision(apply_edit(current, edit), base)
