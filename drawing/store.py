from contextlib import contextmanager
import json

from drawing.revisions import revision_from_record, revision_to_record


class Conflict(ValueError):
    pass


@contextmanager
def transaction(db, *, write=True):
    if db.in_transaction:
        db.execute('SAVEPOINT workbench_step')
        try:
            yield
        except BaseException:
            db.execute('ROLLBACK TO workbench_step')
            raise
        finally:
            db.execute('RELEASE workbench_step')
        return
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


class DrawingStore:
    def __init__(self, db):
        self.db = db

    def initialize(self):
        self.db.execute('''CREATE TABLE IF NOT EXISTS drawing_revisions (
            drawing TEXT NOT NULL, number INTEGER NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (drawing, number))''')
        self.db.execute('''CREATE TABLE IF NOT EXISTS drawing_heads (
            drawing TEXT PRIMARY KEY, number INTEGER NOT NULL,
            FOREIGN KEY (drawing, number) REFERENCES drawing_revisions (drawing, number))''')

    def drawing_ids(self):
        return tuple(row[0] for row in self.db.execute('SELECT drawing FROM drawing_heads ORDER BY drawing'))

    def current_number(self, drawing):
        row = self.db.execute('SELECT number FROM drawing_heads WHERE drawing = ?', (drawing,)).fetchone()
        return row[0] if row else None

    def current(self, drawing):
        row = self.db.execute('''SELECT r.payload FROM drawing_heads h
            JOIN drawing_revisions r ON r.drawing = h.drawing AND r.number = h.number
            WHERE h.drawing = ?''', (drawing,)).fetchone()
        if row is None:
            raise LookupError(f'展图 {drawing} 不存在')
        return revision_from_record(json.loads(row[0]))

    def get_revision(self, drawing, number):
        row = self.db.execute('SELECT payload FROM drawing_revisions WHERE drawing = ? AND number = ?',
                              (drawing, number)).fetchone()
        if row is None:
            raise LookupError(f'展图 {drawing} 的版 {number} 不存在')
        return revision_from_record(json.loads(row[0]))

    def revision_numbers(self, drawing):
        rows = self.db.execute('SELECT number FROM drawing_revisions WHERE drawing = ? ORDER BY number',
                               (drawing,))
        return tuple(row[0] for row in rows)

    def save_revision(self, revision, base):
        with transaction(self.db):
            current = self.current_number(revision.drawing)
            if current != base:
                raise Conflict(f'编辑基础版 {base} 已失效，现版为 {current}')
            if revision.number != (base or 0) + 1:
                raise ValueError('新图版须沿现有版次递增')
            payload = json.dumps(revision_to_record(revision), ensure_ascii=False)
            self.db.execute('INSERT INTO drawing_revisions VALUES (?, ?, ?)',
                            (revision.drawing, revision.number, payload))
            self.db.execute('''INSERT INTO drawing_heads VALUES (?, ?)
                ON CONFLICT (drawing) DO UPDATE SET number = excluded.number''',
                            (revision.drawing, revision.number))
        return revision
