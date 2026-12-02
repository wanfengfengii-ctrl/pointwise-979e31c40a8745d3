from drawing.nodes import required_text
from drawing.store import DrawingStore, transaction
from junctions.history import JunctionStore
from specimens.archive import SampleArchive
from specimens.eligibility import check_eligibility


def issue_sample(db, drawing, revision_number, confirmation_number, source):
    required_text(source, '签发出处')
    with transaction(db):
        revision = DrawingStore(db).get_revision(drawing, revision_number)
        confirmation = JunctionStore(db).get_confirmation(confirmation_number)
        eligibility = check_eligibility(revision, confirmation)
        if not eligibility.allowed:
            raise ValueError(eligibility.message)
        return SampleArchive(db).save(revision, confirmation, source)
