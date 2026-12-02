from dataclasses import dataclass
import json

from drawing.revisions import DrawingRevision, revision_from_record, revision_to_record
from junctions.history import JunctionConfirmation, confirmation_from_record, confirmation_to_record


@dataclass(frozen=True)
class Sample:
    number: int
    revision: DrawingRevision
    confirmation: JunctionConfirmation
    source: str


class SampleArchive:
    def __init__(self, db):
        self.db = db

    def initialize(self):
        self.db.execute('''CREATE TABLE IF NOT EXISTS samples (
            id INTEGER PRIMARY KEY, drawing TEXT NOT NULL, revision INTEGER NOT NULL,
            confirmation INTEGER NOT NULL REFERENCES junction_confirmations (id), payload TEXT NOT NULL,
            FOREIGN KEY (drawing, revision) REFERENCES drawing_revisions (drawing, number))''')
        self.db.execute('CREATE INDEX IF NOT EXISTS samples_drawing ON samples (drawing, id)')

    def save(self, revision, confirmation, source):
        payload = json.dumps({'revision': revision_to_record(revision),
                              'confirmation': confirmation_to_record(confirmation), 'source': source},
                             ensure_ascii=False)
        cursor = self.db.execute('''INSERT INTO samples (drawing, revision, confirmation, payload)
            VALUES (?, ?, ?, ?)''', (revision.drawing, revision.number, confirmation.number, payload))
        return Sample(cursor.lastrowid, revision, confirmation, source)

    def find(self, number):
        row = self.db.execute('SELECT payload FROM samples WHERE id = ?', (number,)).fetchone()
        if row is None:
            return None
        payload = json.loads(row[0])
        return Sample(number, revision_from_record(payload['revision']),
                      confirmation_from_record(payload['confirmation']), payload['source'])

    def numbers_for_drawing(self, drawing):
        rows = self.db.execute('SELECT id FROM samples WHERE drawing = ? ORDER BY id', (drawing,))
        return tuple(row[0] for row in rows)
