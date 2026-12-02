from collections import deque
from dataclasses import dataclass

from drawing.leads import LeadEnd
from drawing.revisions import NamedRoute as NamedRoute


@dataclass(frozen=True)
class RouteStep:
    position: int
    lead: str
    start: str
    end: str
    entry: LeadEnd
    exit: LeadEnd


@dataclass(frozen=True)
class RouteBreak:
    position: int
    node: str
    lead: str
    reason: str


@dataclass(frozen=True)
class RouteTrace:
    route: NamedRoute
    reachable: tuple[str, ...]
    steps: tuple[RouteStep, ...]
    gap: RouteBreak | None


def reachable_nodes(revision, start):
    neighbors = {node.id: set() for node in revision.nodes}
    if not neighbors:
        return ()
    if start not in neighbors:
        raise ValueError(f'未知路线起点 {start}')
    for lead in revision.leads:
        neighbors[lead.start].add(lead.end)
        neighbors[lead.end].add(lead.start)
    reached = {start}
    todo = deque([start])
    while todo:
        node = todo.popleft()
        for neighbor in sorted(neighbors[node] - reached):
            reached.add(neighbor)
            todo.append(neighbor)
    return tuple(sorted(reached))


def trace_route(revision, route):
    reachable = reachable_nodes(revision, route.start)
    leads = revision.lead_map()
    steps = []
    at = route.start
    for position, lead_id in enumerate(route.leads, start=1):
        lead = leads.get(lead_id)
        if lead is None:
            return RouteTrace(route, reachable, tuple(steps), RouteBreak(position, at, lead_id, '引线缺失'))
        if lead.start == at:
            side, destination = 0, lead.end
        elif lead.end == at:
            side, destination = 1, lead.start
        else:
            return RouteTrace(route, reachable, tuple(steps), RouteBreak(position, at, lead_id, '引线不接此点'))
        steps.append(RouteStep(position, lead.id, at, destination, lead.ref(side), lead.ref(1 - side)))
        at = destination
    return RouteTrace(route, reachable, tuple(steps), None)


def route_ends(revision, route, at):
    if at not in revision.node_map():
        raise ValueError(f'未知所核接处 {at}')
    referenced = set(route.leads)
    return tuple(sorted(endpoint for lead in revision.leads if lead.id in referenced
                        for endpoint, node in lead.ends() if node == at))
