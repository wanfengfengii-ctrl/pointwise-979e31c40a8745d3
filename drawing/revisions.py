from dataclasses import asdict, dataclass

from drawing.leads import Lead, index_leads
from drawing.nodes import Node, index_nodes, required_text


@dataclass(frozen=True, order=True)
class NamedRoute:
    id: str
    name: str
    start: str
    leads: tuple[str, ...]

    def __post_init__(self):
        required_text(self.id, '路线号')
        required_text(self.name, '路线名称')
        required_text(self.start, '路线起点')
        if not isinstance(self.leads, tuple):
            raise ValueError('路线引线清单须为有序序列')
        for lead in self.leads:
            required_text(lead, '路线引线号')


@dataclass(frozen=True)
class DrawingRevision:
    drawing: str
    number: int
    title: str
    nodes: tuple[Node, ...]
    leads: tuple[Lead, ...]
    routes: tuple[NamedRoute, ...]
    source: str

    def node_map(self):
        return {node.id: node for node in self.nodes}

    def lead_map(self):
        return {lead.id: lead for lead in self.leads}

    def route_map(self):
        return {route.id: route for route in self.routes}


def build_revision(drawing, number, title, nodes, leads, routes, source):
    required_text(drawing, '展图号')
    required_text(title, '标题')
    required_text(source, '版源')
    if type(number) is not int or number < 1:
        raise ValueError('版号须为正整数')
    node_index = index_nodes(nodes)
    lead_index = index_leads(leads, node_index)
    route_index = {}
    for route in routes:
        if route.id in route_index:
            raise ValueError(f'路线重号 {route.id}')
        if route.start not in node_index:
            raise ValueError(f'路线 {route.id} 引用缺失起点 {route.start}')
        route_index[route.id] = route
    return DrawingRevision(
        drawing, number, title, tuple(sorted(node_index.values())),
        tuple(sorted(lead_index.values())), tuple(sorted(route_index.values())), source,
    )


def revision_to_record(revision):
    record = asdict(revision)
    record['nodes'] = list(record['nodes'])
    record['leads'] = list(record['leads'])
    record['routes'] = [dict(route, leads=list(route['leads'])) for route in record['routes']]
    return record


def revision_from_record(record):
    return build_revision(
        record['drawing'], record['number'], record['title'],
        (Node(**node) for node in record['nodes']),
        (Lead(**lead) for lead in record['leads']),
        (NamedRoute(route['id'], route['name'], route['start'], tuple(route['leads']))
         for route in record['routes']),
        record['source'],
    )
