import json
from dataclasses import dataclass

from drawing.store import Conflict, transaction
from hold.domain import CANCELLED, ISSUED, HoldSubject, WalkSubject
from hold.domain import parse_hold_subject, parse_walk_subject


@dataclass(frozen=True)
class HoldAttempt:
    number: int
    sample: int
    drawing: str
    revision: int
    lead: str
    side: int
    route: str
    status: str
    clamp_subject: str
    walk_subject: str
    start_cycle: int | None
    finish_cycle: int | None
    receipt_number: int | None


ATTEMPT_FIELDS = ('number', 'sample', 'drawing', 'revision', 'lead', 'side', 'route', 'status',
                  'clamp_subject', 'walk_subject', 'start_cycle', 'finish_cycle', 'receipt_number')
ATTEMPT_COLUMNS = ('id', 'sample', 'drawing', 'revision', 'lead', 'side', 'route', 'status',
                   'clamp_subject', 'walk_subject', 'start_cycle', 'finish_cycle', 'receipt_number')
SELECT_COLUMNS = ', '.join(f'{column} AS {field}' for column, field in zip(ATTEMPT_COLUMNS, ATTEMPT_FIELDS))


def attempt_from_row(row):
    return HoldAttempt(**dict(zip(ATTEMPT_FIELDS, row)))


class HoldProofStore:
    def __init__(self, db):
        self.db = db

    def initialize(self):
        self.db.execute('''CREATE TABLE IF NOT EXISTS hold_attempts (
            id INTEGER PRIMARY KEY, sample INTEGER NOT NULL,
            drawing TEXT NOT NULL, revision INTEGER NOT NULL,
            lead TEXT NOT NULL, side INTEGER NOT NULL CHECK (side IN (0, 1)),
            route TEXT NOT NULL, status TEXT NOT NULL,
            clamp_subject TEXT NOT NULL, walk_subject TEXT NOT NULL,
            start_cycle INTEGER, finish_cycle INTEGER, receipt_number INTEGER,
            FOREIGN KEY (sample) REFERENCES samples (id),
            FOREIGN KEY (drawing, revision) REFERENCES drawing_revisions (drawing, number))''')
        self.db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS hold_one_live_per_sample
            ON hold_attempts (sample) WHERE status NOT IN ('cancelled', 'issued')''')
        self.db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS hold_one_receipt_per_sample
            ON hold_attempts (sample) WHERE receipt_number IS NOT NULL''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS hold_actions (
            id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES hold_attempts (id),
            station TEXT NOT NULL CHECK (station IN ('clamp', 'walk')),
            operation TEXT NOT NULL, action TEXT NOT NULL, subject TEXT NOT NULL,
            observed_cycle INTEGER, recorded_seq INTEGER, recorded_cycle INTEGER,
            UNIQUE (station, operation))''')
        self.db.execute('CREATE INDEX IF NOT EXISTS hold_actions_attempt ON hold_actions (attempt_id, id)')
        self.db.execute('''CREATE TABLE IF NOT EXISTS hold_receipts (
            id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL UNIQUE REFERENCES hold_attempts (id),
            sample INTEGER NOT NULL UNIQUE, payload TEXT NOT NULL)''')

    def open_attempt(self, sample, revision, lead, side, route):
        clamp = HoldSubject(sample.number, revision.lead_map()[lead].ref(side))
        walk = WalkSubject(sample.number, route)
        with transaction(self.db):
            live = self.db.execute(
                "SELECT id FROM hold_attempts WHERE sample = ? AND status NOT IN ('cancelled', 'issued')",
                (sample.number,)).fetchone()
            if live is not None:
                raise Conflict(f'试样 #{sample.number} 已有未结清联测，须先取消或签页')
            already = self.db.execute(
                'SELECT id FROM hold_receipts WHERE sample = ?', (sample.number,)).fetchone()
            if already is not None:
                raise Conflict(f'试样 #{sample.number} 已签过联测签页，每件原样至多签一张')
            cursor = self.db.execute('''INSERT INTO hold_attempts
                (sample, drawing, revision, lead, side, route, status, clamp_subject, walk_subject,
                 start_cycle, finish_cycle, receipt_number)
                VALUES (?, ?, ?, ?, ?, ?, 'waiting', ?, ?, NULL, NULL, NULL)''',
                (sample.number, revision.drawing, revision.number, lead, side, route,
                 clamp.label(), walk.label()))
            return self.get_attempt(cursor.lastrowid)

    def get_attempt(self, number):
        row = self.db.execute(
            f"SELECT {SELECT_COLUMNS} FROM hold_attempts WHERE id = ?",
            (number,)).fetchone()
        if row is None:
            raise LookupError(f'联测号 {number} 不存在')
        return attempt_from_row(row)

    def list_attempts(self):
        rows = self.db.execute(
            f"SELECT {SELECT_COLUMNS} FROM hold_attempts ORDER BY id")
        return tuple(attempt_from_row(row) for row in rows)

    def cancel(self, number):
        with transaction(self.db):
            attempt = self.get_attempt(number)
            if attempt.status == ISSUED:
                raise Conflict('已签页的联测不能取消，可按签页号复领原件')
            if attempt.status == CANCELLED:
                raise Conflict('该联测已经取消')
            self.db.execute("UPDATE hold_attempts SET status = 'cancelled' WHERE id = ?", (number,))
            return self.get_attempt(number)

    def remember_observation(self, attempt, station, operation, action, subject, observed_cycle,
                             recorded_seq, recorded_cycle):
        """登记一次馆台经联测页办理的台端动作。

        同号同参重投（例如台端已落库但回件失答）回到原实记，不新增行；
        同号异参由台端 409 先行拒绝，这里再兜底冲突。返回 (是否新登记, 行内容)。
        """
        with transaction(self.db):
            previous = self.db.execute(
                'SELECT id, action, subject, observed_cycle, recorded_seq, recorded_cycle FROM hold_actions '
                'WHERE station = ? AND operation = ?', (station, operation)).fetchone()
            if previous is not None:
                if (previous[1], previous[2]) != (action, subject):
                    raise Conflict('原操作号的动作或对象不同')
                if observed_cycle is not None and previous[3] is None:
                    self.db.execute('UPDATE hold_actions SET observed_cycle = ? WHERE id = ?',
                                    (observed_cycle, previous[0]))
                    self._freeze_supporting_cycle(attempt.number, action, observed_cycle)
                if recorded_seq is not None and previous[4] is None:
                    self.db.execute('UPDATE hold_actions SET recorded_seq = ?, recorded_cycle = ? WHERE id = ?',
                                    (recorded_seq, recorded_cycle, previous[0]))
                row = self.db.execute(
                    'SELECT station, operation, action, subject, observed_cycle, recorded_seq, '
                    'recorded_cycle FROM hold_actions WHERE id = ?', (previous[0],)).fetchone()
                return False, self._action_dict(row)
            cursor = self.db.execute('''INSERT INTO hold_actions
                (attempt_id, station, operation, action, subject, observed_cycle, recorded_seq, recorded_cycle)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                (attempt.number, station, operation, action, subject, observed_cycle,
                 recorded_seq, recorded_cycle))
            self._freeze_supporting_cycle(attempt.number, action, observed_cycle)
            row = self.db.execute(
                'SELECT station, operation, action, subject, observed_cycle, recorded_seq, '
                'recorded_cycle FROM hold_actions WHERE id = ?', (cursor.lastrowid,)).fetchone()
            return True, self._action_dict(row)

    def _freeze_supporting_cycle(self, attempt_number, action, observed_cycle):
        """起步/完成时观测到的夹台承托任次只在首次取得非空值时冻结。"""
        if observed_cycle is None or action not in ('start', 'finish'):
            return
        column = 'start_cycle' if action == 'start' else 'finish_cycle'
        self.db.execute(
            f'UPDATE hold_attempts SET {column} = ? WHERE id = ? AND {column} IS NULL',
            (observed_cycle, attempt_number))

    @staticmethod
    def _action_dict(row):
        return dict(zip(('station', 'operation', 'action', 'subject', 'observed_cycle',
                         'recorded_seq', 'recorded_cycle'), row))

    def observed_operations(self, attempt_number):
        rows = self.db.execute('''SELECT station, operation, action, subject, observed_cycle,
            recorded_seq, recorded_cycle FROM hold_actions WHERE attempt_id = ? ORDER BY id''',
            (attempt_number,))
        return tuple(dict(zip(('station', 'operation', 'action', 'subject', 'observed_cycle',
                               'recorded_seq', 'recorded_cycle'), row)) for row in rows)

    def save_receipt(self, attempt, receipt_payload):
        with transaction(self.db):
            if self.db.execute('SELECT id FROM hold_receipts WHERE attempt_id = ?',
                               (attempt.number,)).fetchone() is not None:
                return self.get_receipt_by_attempt(attempt.number)
            cursor = self.db.execute(
                'INSERT INTO hold_receipts (attempt_id, sample, payload) VALUES (?, ?, ?)',
                (attempt.number, attempt.sample, json.dumps(receipt_payload, ensure_ascii=False)))
            number = cursor.lastrowid
            self.db.execute('UPDATE hold_attempts SET status = ?, receipt_number = ? WHERE id = ?',
                            (ISSUED, number, attempt.number))
            return number, receipt_payload

    def get_receipt(self, number):
        row = self.db.execute('SELECT payload FROM hold_receipts WHERE id = ?', (number,)).fetchone()
        if row is None:
            return None
        return json.loads(row[0])

    def get_receipt_by_attempt(self, attempt_number):
        row = self.db.execute('SELECT id, payload FROM hold_receipts WHERE attempt_id = ?',
                              (attempt_number,)).fetchone()
        if row is None:
            return None
        return row[0], json.loads(row[1])

    def subjects(self, attempt):
        return parse_hold_subject(attempt.clamp_subject), parse_walk_subject(attempt.walk_subject)
