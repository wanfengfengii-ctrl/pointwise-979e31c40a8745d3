from dataclasses import dataclass, replace

from drawing.leads import Lead, LeadEnd, replace_lead_end
from drawing.revisions import DrawingRevision, NamedRoute, build_revision
from drawing.store import Conflict
from junctions.history import Assignment, JunctionChange


@dataclass(frozen=True)
class RestorationInput:
    current: DrawingRevision
    change: JunctionChange
    leads: tuple[Lead, ...]
    routes: tuple[NamedRoute, ...]
    pending: tuple[LeadEnd, ...]
    fixed: Assignment


def prepare_restoration(current, change, edited_routes=()):
    if change.closed or change.drawing != current.drawing or current.number < change.merged:
        raise Conflict('该暂并不能用于现图')
    nodes = current.node_map()
    if change.junction not in nodes or any(node.id in nodes for node in change.originals):
        raise Conflict('现图缺少暂并接点或已占用原接点号')
    originals = dict(change.origins)
    pending, fixed, leads = [], [], []
    for lead in current.leads:
        restored = lead
        for endpoint, node in lead.ends():
            if node != change.junction:
                fixed.append((endpoint, node))
            elif endpoint in originals:
                node = originals[endpoint]
                fixed.append((endpoint, node))
                restored = replace_lead_end(restored, endpoint, node)
            else:
                pending.append(endpoint)
        leads.append(restored)
    routes = tuple(current.routes)
    return RestorationInput(current, change, tuple(leads), routes, tuple(sorted(pending)), tuple(sorted(fixed)))


def restored_routes(prepared, leads, edited_routes):
    starts = dict(prepared.change.route_starts)
    original_nodes = tuple(node.id for node in prepared.change.originals)
    for route in prepared.routes:
        if route.start != prepared.change.junction:
            yield route
            continue
        if route.id in starts and route.id not in edited_routes:
            yield replace(route, start=starts[route.id])
            continue
        lead = leads.get(route.leads[0]) if route.leads else None
        candidates = sorted({node for _, node in lead.ends() if node in original_nodes}) if lead else []
        # A route authored at the temporary point starts on its first restored line if possible.
        yield replace(route, start=candidates[0] if candidates else original_nodes[0])


def restore_connections(prepared, assignment, edited_routes=()):
    nodes = prepared.current.node_map()
    del nodes[prepared.change.junction]
    for node in prepared.change.originals:
        nodes[node.id] = node
    allowed = {node.id for node in prepared.change.originals}
    choices = dict(assignment)
    if len(choices) != len(assignment) or set(choices) != set(prepared.pending):
        raise ValueError('接法须覆盖所有待归位线端')
    if set(choices.values()) - allowed:
        raise ValueError('待归位线端只能接回原接点')
    leads = {lead.id: lead for lead in prepared.leads}
    for endpoint, node in choices.items():
        leads[endpoint.lead] = replace_lead_end(leads[endpoint.lead], endpoint, node)
    routes = restored_routes(prepared, leads, set(edited_routes))
    current = prepared.current
    return build_revision(current.drawing, current.number + 1, current.title, nodes.values(), leads.values(),
                          routes, f'撤并 #{prepared.change.number}')
