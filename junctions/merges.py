from dataclasses import replace

from drawing.leads import replace_lead_end
from drawing.nodes import Node
from drawing.revisions import build_revision
from drawing.store import Conflict, DrawingStore, transaction
from junctions.history import JunctionStore


def build_merge_revision(current, left, right, junction):
    if left == right:
        raise ValueError('暂并须选择两个不同接点')
    nodes = current.node_map()
    for node in (left, right):
        if node not in nodes:
            raise ValueError(f'未知原接点 {node}')
    if junction.id in nodes:
        raise ValueError(f'暂并接点重号 {junction.id}')
    originals = tuple(sorted((nodes.pop(left), nodes.pop(right))))
    nodes[junction.id] = junction
    pair = {left, right}
    origins, rewritten = [], []
    for lead in current.leads:
        moved = lead
        for endpoint, node in lead.ends():
            if node in pair:
                origins.append((endpoint, node))
                moved = replace_lead_end(moved, endpoint, junction.id)
        rewritten.append(moved)
    routes, route_starts = [], []
    for route in current.routes:
        if route.start in pair:
            route_starts.append((route.id, route.start))
            route = replace(route, start=junction.id)
        routes.append(route)
    revision = build_revision(current.drawing, current.number + 1, current.title, nodes.values(), rewritten,
                              routes, f'暂并 {left}、{right} 为 {junction.id}')
    return revision, originals, tuple(sorted(origins)), tuple(route_starts)


def merge_junctions(db, drawing, base, left, right, junction):
    with transaction(db):
        store, history = DrawingStore(db), JunctionStore(db)
        current = store.current(drawing)
        if current.number != base:
            raise Conflict(f'暂并基础版 {base} 已失效，现版为 {current.number}')
        if history.active_change(drawing) is not None:
            raise Conflict('该展图已有在办暂并')
        revision, originals, origins, route_starts = build_merge_revision(current, left, right, junction)
        store.save_revision(revision, base)
        change = history.record_merge(revision, base, junction.id, originals, origins, route_starts)
        return revision, change
