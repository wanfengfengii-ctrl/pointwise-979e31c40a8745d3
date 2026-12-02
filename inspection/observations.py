from dataclasses import dataclass
import json

from drawing.leads import LeadEnd, end_from_record, end_to_record
from drawing.nodes import required_text
from drawing.store import transaction
from inspection.routes import route_ends


@dataclass(frozen=True)
class Observation:
    number: int
    drawing: str
    revision: int
    route: str
    at: str
    left: LeadEnd
    right: LeadEnd
    relation: str
    source: str


class ObservationStore:
    def __init__(self, db):
        self.db = db

    def initialize(self):
        self.db.execute('''CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY, drawing TEXT NOT NULL, revision INTEGER NOT NULL,
            route TEXT NOT NULL, at_node TEXT NOT NULL, left_end TEXT NOT NULL,
            right_end TEXT NOT NULL, relation TEXT NOT NULL, source TEXT NOT NULL,
            FOREIGN KEY (drawing, revision) REFERENCES drawing_revisions (drawing, number))''')
        self.db.execute('CREATE INDEX IF NOT EXISTS observations_drawing ON observations (drawing, id)')

    def record(self, revision, route_id, at, left, right, relation, source):
        required_text(source, '核校出处')
        if relation not in ('same', 'different'):
            raise ValueError('核校关系须为同接或分接')
        route = revision.route_map().get(route_id)
        if route is None:
            raise ValueError(f'未知路线 {route_id}')
        eligible = route_ends(revision, route, at)
        for endpoint in (left, right):
            if endpoint not in eligible:
                raise ValueError(f'引线 {endpoint.lead}[{endpoint.side}] 不在路线 {route_id} 的接处 {at}')
        if left == right:
            raise ValueError('须选择两个不同线端')
        with transaction(self.db):
            cursor = self.db.execute('''INSERT INTO observations
                (drawing, revision, route, at_node, left_end, right_end, relation, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)''', (
                revision.drawing, revision.number, route_id, at, json.dumps(end_to_record(left)),
                json.dumps(end_to_record(right)), relation, source,
            ))
        return Observation(cursor.lastrowid, revision.drawing, revision.number, route_id, at,
                           left, right, relation, source)

    def list_for_drawing(self, drawing):
        rows = self.db.execute('''SELECT id, drawing, revision, route, at_node, left_end, right_end,
            relation, source FROM observations WHERE drawing = ? ORDER BY id''', (drawing,))
        return tuple(Observation(number, drawing, revision, route, at, end_from_record(json.loads(left)),
                                 end_from_record(json.loads(right)), relation, source)
                     for number, drawing, revision, route, at, left, right, relation, source in rows)


def applicable_observations(revision, observations):
    ends = {endpoint for lead in revision.leads for endpoint, _ in lead.ends()}
    return tuple(sorted((fact for fact in observations if fact.drawing == revision.drawing
                         and fact.revision <= revision.number and fact.left in ends and fact.right in ends),
                        key=lambda fact: fact.number))
