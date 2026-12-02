from dataclasses import dataclass, replace

from drawing.nodes import required_text


@dataclass(frozen=True, order=True)
class LeadEnd:
    lead: str
    side: int
    born: int

    def __post_init__(self):
        required_text(self.lead, '引线号')
        if type(self.side) is not int or self.side not in (0, 1):
            raise ValueError('端位须为 0 或 1')
        if type(self.born) is not int or self.born < 1:
            raise ValueError('无效的引线生存期')


@dataclass(frozen=True, order=True)
class Lead:
    id: str
    name: str
    start: str
    end: str
    born: int

    def __post_init__(self):
        required_text(self.name, '引线名称')
        required_text(self.start, '引线端点')
        required_text(self.end, '引线端点')
        self.ref(0)

    def ref(self, side):
        return LeadEnd(self.id, side, self.born)

    def ends(self):
        return ((self.ref(0), self.start), (self.ref(1), self.end))


def index_leads(leads, nodes):
    indexed = {}
    for lead in leads:
        if lead.id in indexed:
            raise ValueError(f'引线重号 {lead.id}')
        for endpoint, node in lead.ends():
            if node not in nodes:
                raise ValueError(f'引线 {lead.id}[{endpoint.side}] 引用缺失接点 {node}')
        indexed[lead.id] = lead
    return indexed


def replace_lead_end(lead, endpoint, node):
    if endpoint != lead.ref(endpoint.side):
        raise ValueError(f'线端 {endpoint.lead}[{endpoint.side}] 不属于当前引线')
    if endpoint.side == 0:
        return replace(lead, start=node)
    return replace(lead, end=node)


def end_to_record(endpoint):
    return [endpoint.lead, endpoint.side, endpoint.born]


def end_from_record(record):
    if not isinstance(record, list) or len(record) != 3:
        raise ValueError('无效的线端记录')
    return LeadEnd(*record)
