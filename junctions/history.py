from dataclasses import asdict, dataclass
import json

from drawing.leads import LeadEnd, end_from_record, end_to_record
from drawing.nodes import Node, required_text


Assignment = tuple[tuple[LeadEnd, str], ...]


def assignment_to_record(assignment):
    return [[*end_to_record(endpoint), node] for endpoint, node in assignment]


def assignment_from_record(record):
    if not isinstance(record, list):
        raise ValueError('须提交一套完整接法')
    assignment = {}
    for item in record:
        if not isinstance(item, list) or len(item) != 4:
            raise ValueError('接法包含无效线端')
        endpoint = end_from_record(item[:3])
        if endpoint in assignment:
            raise ValueError('接法包含重复线端')
        assignment[endpoint] = required_text(item[3], '接法点号')
    return tuple(sorted(assignment.items()))


@dataclass(frozen=True)
class JunctionChange:
    number: int
    drawing: str
    base: int
    merged: int
    junction: str
    originals: tuple[Node, Node]
    origins: Assignment
    route_starts: tuple[tuple[str, str], ...]
    closed: bool


@dataclass(frozen=True)
class ProofReceipt:
    number: int
    change: int
    revision: int
    options: tuple[Assignment, ...]
    observations: tuple[int, ...]


@dataclass(frozen=True)
class JunctionConfirmation:
    number: int
    drawing: str
    change: int
    proof: int
    proof_revision: int
    from_revision: int
    revision: int
    choice: Assignment
    observations: tuple[int, ...]


def confirmation_to_record(confirmation):
    record = asdict(confirmation)
    record['choice'] = assignment_to_record(confirmation.choice)
    return record


def confirmation_from_record(record):
    return JunctionConfirmation(record['number'], record['drawing'], record['change'], record['proof'],
                                record['proof_revision'], record['from_revision'], record['revision'],
                                assignment_from_record(record['choice']), tuple(record['observations']))


def encode(record):
    return json.dumps(record, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


class JunctionStore:
    def __init__(self, db):
        self.db = db

    def initialize(self):
        self.db.execute('''CREATE TABLE IF NOT EXISTS junction_changes (
            id INTEGER PRIMARY KEY, drawing TEXT NOT NULL, base INTEGER NOT NULL,
            merged INTEGER NOT NULL, payload TEXT NOT NULL, closed INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (drawing, merged) REFERENCES drawing_revisions (drawing, number))''')
        self.db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS junction_active
            ON junction_changes (drawing) WHERE closed = 0''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS junction_proofs (
            id INTEGER PRIMARY KEY, change_id INTEGER NOT NULL REFERENCES junction_changes (id),
            revision INTEGER NOT NULL, payload TEXT NOT NULL, UNIQUE (change_id, revision, payload))''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS junction_confirmations (
            id INTEGER PRIMARY KEY, change_id INTEGER NOT NULL UNIQUE REFERENCES junction_changes (id),
            drawing TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
            UNIQUE (drawing, revision),
            FOREIGN KEY (drawing, revision) REFERENCES drawing_revisions (drawing, number))''')

    def _change(self, row):
        number, drawing, base, merged, payload, closed = row
        record = json.loads(payload)
        originals = tuple(Node(**node) for node in record['originals'])
        origins = assignment_from_record(record['origins'])
        route_starts = tuple(tuple(item) for item in record['route_starts'])
        return JunctionChange(number, drawing, base, merged, record['junction'], originals,
                              origins, route_starts, bool(closed))

    def get_change(self, number):
        row = self.db.execute('SELECT * FROM junction_changes WHERE id = ?', (number,)).fetchone()
        if row is None:
            raise LookupError(f'暂并记录 {number} 不存在')
        return self._change(row)

    def active_change(self, drawing):
        row = self.db.execute('SELECT * FROM junction_changes WHERE drawing = ? AND closed = 0',
                              (drawing,)).fetchone()
        return self._change(row) if row else None

    def record_merge(self, revision, base, junction, originals, origins, route_starts):
        payload = encode({'junction': junction, 'originals': [asdict(node) for node in originals],
                          'origins': assignment_to_record(origins), 'route_starts': route_starts})
        cursor = self.db.execute('''INSERT INTO junction_changes (drawing, base, merged, payload)
            VALUES (?, ?, ?, ?)''', (revision.drawing, base, revision.number, payload))
        return self.get_change(cursor.lastrowid)

    def remember_proof(self, change, proof):
        payload = encode({'options': [assignment_to_record(option) for option in proof.options],
                          'observations': proof.observations})
        fields = (change.number, proof.revision, payload)
        self.db.execute('''INSERT INTO junction_proofs (change_id, revision, payload) VALUES (?, ?, ?)
            ON CONFLICT (change_id, revision, payload) DO NOTHING''', fields)
        number = self.db.execute('''SELECT id FROM junction_proofs
            WHERE change_id = ? AND revision = ? AND payload = ?''', fields).fetchone()[0]
        return ProofReceipt(number, change.number, proof.revision, proof.options, proof.observations)

    def get_proof(self, number, change):
        row = self.db.execute('SELECT revision, payload FROM junction_proofs WHERE id = ? AND change_id = ?',
                              (number, change)).fetchone()
        if row is None:
            return None
        revision, payload = row
        record = json.loads(payload)
        return ProofReceipt(number, change, revision,
                            tuple(assignment_from_record(option) for option in record['options']),
                            tuple(record['observations']))

    def record_confirmation(self, change, receipt, current, revision, choice, observations):
        confirmation = JunctionConfirmation(0, revision.drawing, change.number, receipt.number,
                                            receipt.revision, current.number, revision.number, choice, observations)
        payload = confirmation_to_record(confirmation)
        del payload['number']
        cursor = self.db.execute('''INSERT INTO junction_confirmations (change_id, drawing, revision, payload)
            VALUES (?, ?, ?, ?)''', (change.number, revision.drawing, revision.number, encode(payload)))
        self.db.execute('UPDATE junction_changes SET closed = 1 WHERE id = ?', (change.number,))
        return confirmation_from_record(dict(payload, number=cursor.lastrowid))

    def get_confirmation(self, number):
        row = self.db.execute('SELECT payload FROM junction_confirmations WHERE id = ?', (number,)).fetchone()
        if row is None:
            return None
        return confirmation_from_record(dict(json.loads(row[0]), number=number))
