from dataclasses import dataclass

from drawing.revisions import DrawingRevision
from drawing.store import Conflict, DrawingStore, transaction
from inspection.observations import ObservationStore
from junctions.history import Assignment, JunctionConfirmation, JunctionStore, ProofReceipt
from junctions.proposals import ProofOptions, build_proof
from junctions.restoration import prepare_restoration, restore_connections


@dataclass(frozen=True)
class ConfirmationResult:
    status: str
    current_proof: ProofOptions
    receipt: ProofReceipt | None = None
    chosen: Assignment | None = None
    revision: DrawingRevision | None = None
    confirmation: JunctionConfirmation | None = None


def open_change(history, drawing, change_number):
    change = history.get_change(change_number)
    if change.drawing != drawing:
        raise LookupError(f'展图 {drawing} 没有暂并记录 {change_number}')
    if change.closed:
        raise Conflict(f'暂并 #{change_number} 已结清')
    return change


def build_current_proof(db, current, change):
    return build_proof(current, change, ObservationStore(db).list_for_drawing(current.drawing))


def route_edits_since_merge(store, current, change):
    edited = set()
    for number in range(change.merged + 1, current.number + 1):
        source = store.get_revision(current.drawing, number).source
        for prefix in ('编辑 put_route ', '编辑 remove_route '):
            if source.startswith(prefix):
                edited.add(source[len(prefix):])
    return edited


def confirm_restoration(db, drawing, change_number, proof_number, choice):
    with transaction(db):
        drawings, history = DrawingStore(db), JunctionStore(db)
        change = open_change(history, drawing, change_number)
        current = drawings.current(drawing)
        original = history.get_proof(proof_number, change.number)
        proof = build_current_proof(db, current, change)
        if original is None or choice not in original.options or choice not in proof.options:
            receipt = history.remember_proof(change, proof) if proof.options else None
            if original is None or choice not in original.options:
                return ConfirmationResult('invalid-selection', proof, receipt)
            return ConfirmationResult('stale-selection', proof, receipt, choice)
        prepared = prepare_restoration(current, change)
        edited_routes = route_edits_since_merge(drawings, current, change)
        revision = restore_connections(prepared, choice, edited_routes)
        drawings.save_revision(revision, current.number)
        confirmed = history.record_confirmation(change, original, current, revision, choice, proof.observations)
        return ConfirmationResult('confirmed', proof, chosen=choice, revision=revision, confirmation=confirmed)
