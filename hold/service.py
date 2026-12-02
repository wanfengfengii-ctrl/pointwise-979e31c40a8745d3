"""联测办理服务：馆台编排两台实况，决定签发资格。"""
import json
from dataclasses import dataclass

from drawing.revisions import revision_to_record
from hold.client import StationRejected, StationUnavailable
from hold.domain import (CANCELLED, ELIGIBLE, INTERRUPTED, ISSUED, WAITING, assess,
                         endpoint_on_route, parse_hold_subject, parse_walk_subject,
                         trace_named_route)
from hold.store import HoldProofStore
from specimens.archive import SampleArchive


CLAMP_ACTIONS = ('grip', 'release')
WALK_ACTIONS = ('start', 'finish')
ACTION_STATION = {'grip': 'clamp', 'release': 'clamp', 'start': 'walk', 'finish': 'walk'}


class HoldConflict(RuntimeError):
    pass


class HoldInput(RuntimeError):
    pass


def _station_view(role, snapshot, subject, observed_cycles):
    """组装单台实况；台端不可达或对象未核实都明确标记。"""
    observed = tuple(item for item in observed_cycles if item['station'] == role)
    if snapshot is None:
        return {'role': role, 'subject': subject, 'verified': False,
                'state': 'unavailable', 'active_cycle': None, 'events': [],
                'observed': observed}
    events = [event for event in snapshot.get('events', ()) if event.get('subject') == subject]
    active = snapshot.get('active')
    active_cycle = active['cycle'] if active and active.get('subject') == subject else None
    return {'role': role, 'subject': subject, 'verified': True,
            'state': snapshot.get('role', role), 'active_cycle': active_cycle,
            'events': events, 'observed': observed}


@dataclass(frozen=True)
class HoldView:
    attempt: object
    status: str
    reason: str
    clamp: dict
    walk: dict
    number: int | None
    trace: object


class HoldProofService:
    def __init__(self, db, gateway):
        self.db = db
        self.store = HoldProofStore(db)
        self.gateway = gateway

    def _sample_revision(self, sample_number):
        sample = SampleArchive(self.db).find(sample_number)
        if sample is None:
            raise LookupError(f'普通试样 #{sample_number} 不存在')
        return sample, sample.revision

    def open(self, sample_number, lead, side, route):
        sample, revision = self._sample_revision(sample_number)
        lead_obj = revision.lead_map().get(lead)
        if lead_obj is None:
            raise HoldInput(f'固定图版没有引线 {lead}')
        if side not in (0, 1):
            raise HoldInput('端位须为 0 或 1')
        endpoint = lead_obj.ref(side)
        try:
            trace = trace_named_route(revision, route)
        except ValueError as error:
            raise HoldInput(str(error)) from None
        if not endpoint_on_route(trace, endpoint):
            raise HoldInput(f'线端 {lead}[{side}] 不在路线 {route} 上')
        return self.store.open_attempt(sample, revision, lead, side, route)

    def view(self, number):
        attempt = self.store.get_attempt(number)
        clamp_subject, walk_subject = self.store.subjects(attempt)
        clamp_snapshot = self.gateway.snapshot('clamp')
        walk_snapshot = self.gateway.snapshot('walk')
        observed = self.store.observed_operations(number)
        result = assess({'status': attempt.status,
                         'clamp_subject': clamp_subject.label(),
                         'walk_subject': walk_subject.label(),
                         'start_cycle': attempt.start_cycle,
                         'finish_cycle': attempt.finish_cycle},
                        (clamp_snapshot or {}).get('events', ()),
                        (walk_snapshot or {}).get('events', ()))
        clamp = _station_view('clamp', clamp_snapshot, clamp_subject.label(), observed)
        walk = _station_view('walk', walk_snapshot, walk_subject.label(), observed)
        trace = None
        try:
            sample, revision = self._sample_revision(attempt.sample)
            trace = trace_named_route(revision, attempt.route)
        except (LookupError, ValueError):
            trace = None
        status = attempt.status if attempt.status in (CANCELLED, ISSUED) else result.status
        return HoldView(attempt, status, result.reason, clamp, walk, attempt.receipt_number, trace)

    def status_json(self, number):
        view = self.view(number)
        return {'attempt': view.attempt.number, 'sample': view.attempt.sample,
                'lead': view.attempt.lead, 'side': view.attempt.side,
                'route': view.attempt.route, 'clamp': view.clamp, 'walk': view.walk,
                'status': view.status, 'number': view.number}

    def station_action(self, number, operation, action, subject):
        attempt = self.store.get_attempt(number)
        if attempt.status in (CANCELLED, ISSUED):
            raise HoldConflict('该联测已结束，台端动作不再受理')
        role = ACTION_STATION.get(action)
        if role is None:
            raise HoldInput('未知台端动作')
        allowed = CLAMP_ACTIONS if role == 'clamp' else WALK_ACTIONS
        if action not in allowed:
            raise HoldInput('该台端不办理此动作')
        expected = attempt.clamp_subject if role == 'clamp' else attempt.walk_subject
        if subject != expected:
            raise HoldInput(f'本联测的现场对象应为 {expected}')
        if role == 'clamp':
            parse_hold_subject(subject)
        else:
            parse_walk_subject(subject)
        snapshot = self.gateway.snapshot(role)
        if snapshot is None:
            raise StationUnavailable(f'{role} 台端暂不可达，动作未受理')

        def active_cycle(snap, target):
            active = snap.get('active')
            if active is not None and active.get('subject') == target:
                return active['cycle']
            return None

        # 校样桌动作还须向夹台请求承托实夹任次（两库不共用台钟，只能凭请求）。
        supporting_cycle = None
        if role == 'walk':
            clamp_snapshot = self.gateway.snapshot('clamp')
            if clamp_snapshot is not None:
                supporting_cycle = active_cycle(clamp_snapshot, attempt.clamp_subject)
        # 本台动作受理后仍在办的本台任次，用于回件失答后的幂等复查。
        observed_cycle = active_cycle(snapshot, subject) if action in ('start', 'grip') else None
        try:
            self.gateway.record(role, operation, action, subject)
        except StationRejected as rejected:
            raise HoldConflict(rejected.message) from None
        refreshed = self.gateway.snapshot(role)
        recorded_seq = recorded_cycle = None
        if refreshed is not None:
            matches = [event for event in refreshed.get('events', ())
                       if event.get('subject') == subject and event.get('action') == action]
            if matches:
                latest = matches[-1]
                recorded_seq, recorded_cycle = latest['seq'], latest['cycle']
            if action in ('start', 'grip'):
                observed_cycle = active_cycle(refreshed, subject) or observed_cycle
        if role == 'walk':
            # 起步、完成承托的夹台实夹任次；夹台不可达或无在办实夹则留空（欠证）。
            clamp_after = self.gateway.snapshot('clamp')
            if clamp_after is not None:
                supporting_cycle = (active_cycle(clamp_after, attempt.clamp_subject)
                                    or supporting_cycle)
            observed_cycle = supporting_cycle
        self.store.remember_observation(attempt, role, operation, action, subject,
                                        observed_cycle, recorded_seq, recorded_cycle)
        return self.view(number)

    def cancel(self, number):
        return self.store.cancel(number)

    def issue(self, number):
        attempt = self.store.get_attempt(number)
        existing = self.store.get_receipt_by_attempt(number)
        if existing is not None:
            return existing[0], existing[1]
        view = self.view(number)
        if view.status != ELIGIBLE:
            reason_map = {WAITING: '欠证：整程实夹或实走依据尚未核实',
                          INTERRUPTED: '已证中断：实走途中发生实解，同一次实夹未覆盖全程',
                          CANCELLED: '该联测已取消', ISSUED: '该联测已签页'}
            raise HoldConflict(reason_map.get(view.status, f'当前状态 {view.status} 不能签页'))
        sample, revision = self._sample_revision(attempt.sample)
        clamp_cycle = view.attempt.start_cycle
        walk_cycle = next((item['recorded_cycle'] for item in view.walk['observed']
                           if item['action'] == 'start'), None)
        evidence = self._evidence(view, revision)
        payload = {'number': None, 'attempt': attempt.number, 'sample': attempt.sample,
                   'drawing': revision.drawing, 'revision': revision.number,
                   'lead': attempt.lead, 'side': attempt.side, 'route': attempt.route,
                   'clamp': {'subject': attempt.clamp_subject, 'cycle': clamp_cycle,
                             'events': view.clamp['events']},
                   'walk': {'subject': attempt.walk_subject, 'cycle': walk_cycle,
                            'events': view.walk['events']},
                   'evidence': evidence,
                   'frozen_revision': revision_to_record(revision),
                   'confirmation': sample.confirmation.number,
                   'source': sample.source}
        receipt_number, saved = self.store.save_receipt(attempt, payload)
        saved['number'] = receipt_number
        # 回填签页号并冻结。
        self.db.execute('UPDATE hold_receipts SET payload = ? WHERE id = ?',
                        (json.dumps(saved, ensure_ascii=False), receipt_number))
        return receipt_number, saved

    def _evidence(self, view, revision):
        trace = trace_named_route(revision, view.attempt.route)
        steps = [{'position': step.position, 'lead': step.lead, 'from': step.start, 'to': step.end}
                 for step in trace.steps]
        return {'route_trace': steps,
                'clamp_observations': list(view.clamp['observed']),
                'walk_observations': list(view.walk['observed']),
                'rule': '同一次实夹须覆盖本趟实走的实际起步、实际完成及全程；中途实解即中断'}

    def receipt(self, number):
        payload = self.store.get_receipt(number)
        if payload is None:
            raise LookupError(f'签页号 {number} 不存在')
        return payload
