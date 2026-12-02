import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from field_exercise import originals
from field_stations import open_station
from hold.client import StationClient, StationGateway
from hold.domain import ELIGIBLE, INTERRUPTED, ISSUED, WAITING, CANCELLED
from hold.store import HoldProofStore
from tests.fixtures import Browser, Forms
from web.server import connect, initialize_database, open_server


def serve_station(role, path):
    server = open_station(role, path, 0)
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
    thread.start()
    return server, Browser(server.server_port)


class HoldProofTestBase(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory(prefix='hold-test-')
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        self.hall_db = root / 'hall.db'
        originals(self.hall_db)
        self.clamp_server, self.clamp_browser = serve_station('clamp', root / 'clamp.db')
        self.walk_server, self.walk_browser = serve_station('walk', root / 'walk.db')
        self.addCleanup(self.stop_stations)
        gateway = StationGateway(StationClient(self.clamp_browser.base),
                                 StationClient(self.walk_browser.base))
        import web.server as server_module
        self._old_gateway = server_module.HOLD_GATEWAY
        server_module.HOLD_GATEWAY = gateway
        self.addCleanup(lambda: setattr(server_module, 'HOLD_GATEWAY', self._old_gateway))
        self.http = open_server(self.hall_db, 0)
        self.thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_hall)
        self.browser = Browser(self.http.server_port)

    def stop_stations(self):
        for server in (self.clamp_server, self.walk_server):
            server.shutdown()
            server.server_close()

    def stop_hall(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=5)

    def restart_hall(self):
        self.stop_hall()
        self.http = open_server(self.hall_db, 0)
        self.thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()
        self.browser = Browser(self.http.server_port)

    def open_attempt(self, sample=1, lead='c', side='0', route='r-c', status=201):
        return self.browser.post('/hold-proof/open', {'sample': sample, 'lead': lead, 'side': side,
                                                       'route': route})

    def open_first(self):
        reply = self.open_attempt()
        self.assertEqual(reply.status, 201, reply.body)
        return reply.body

    def station_form(self, page_body, action_label):
        forms = [form for form in Forms(page_body).forms if form.action == '/hold-proof/station']
        match = [form for form in forms if form.hidden.get('action') == action_label]
        self.assertEqual(len(match), 1, page_body)
        return match[0]

    def station_submit(self, page_body, action, operation):
        form = self.station_form(page_body, action)
        payload = dict(form.hidden, operation=operation)
        return self.browser.post(form.action, payload)

    def status_json(self, attempt):
        reply = self.browser.get('/hold-proof/status.json', attempt=attempt)
        self.assertEqual(reply.status, 200, reply.body)
        return json.loads(reply.body)

    def grip(self, page, operation):
        return self.station_submit(page, 'grip', operation)

    def release(self, page, operation):
        return self.station_submit(page, 'release', operation)

    def start_walk(self, page, operation):
        return self.station_submit(page, 'start', operation)

    def finish_walk(self, page, operation):
        return self.station_submit(page, 'finish', operation)

class HappyPathTests(HoldProofTestBase):
    def test_replacement_before_start_keeps_one_continuous_hold(self):
        opened = self.open_attempt()
        self.assertEqual(opened.status, 201, opened.body)
        attempt = self.status_json(1)['attempt']
        page = self.browser.get('/hold-proof', attempt=attempt).body

        page = self.grip(page, 'c1').body          # 第一次实夹
        page = self.release(page, 'c2').body       # 起步前实解
        page = self.grip(page, 'c3').body          # 重新夹紧，新实夹任次
        page = self.start_walk(page, 'w1').body    # 起步，观测新实夹
        page = self.finish_walk(page, 'w2').body   # 完成，仍是同一实夹

        data = self.status_json(attempt)
        self.assertEqual(data['status'], ELIGIBLE, data)
        self.assertEqual(data['clamp']['active_cycle'], 3)
        self.assertEqual(data['walk']['active_cycle'], None)

        issued = self.browser.post('/hold-proof/issue', {'attempt': attempt})
        self.assertEqual(issued.status, 201, issued.body)
        self.assertIn('data-number="1"', issued.body)
        receipt = self.browser.get('/hold-proof/receipt.json', number=1)
        payload = json.loads(receipt.body)
        self.assertEqual(payload['attempt'], attempt)
        self.assertEqual(payload['sample'], 1)
        self.assertEqual(payload['clamp']['cycle'], 3)
        self.assertEqual(payload['walk']['cycle'], 1)
        self.assertEqual([step['lead'] for step in payload['evidence']['route_trace']], ['r', 'c'])

        # 同号重签复领原件。
        again = self.browser.post('/hold-proof/issue', {'attempt': attempt})
        self.assertEqual(again.status, 201)
        self.assertEqual(again.body, issued.body)

        # 重开馆台后仍能按签页号核回全部冻结依据。
        self.restart_hall()
        reopened_html = self.browser.get('/hold-proof/receipt', number=1)
        self.assertEqual(reopened_html.status, 200)
        self.assertEqual(reopened_html.body, issued.body)
        reopened = json.loads(self.browser.get('/hold-proof/receipt.json', number=1).body)
        self.assertEqual(reopened['frozen_revision']['drawing'], 'gallery')
        self.assertEqual((reopened['lead'], reopened['side'], reopened['route']), ('c', 0, 'r-c'))
        self.assertEqual(reopened['clamp']['cycle'], payload['clamp']['cycle'])
        self.assertEqual(reopened['walk']['cycle'], payload['walk']['cycle'])

        # 同一原样不能再开第二张联测签页。
        second = self.open_attempt(sample=1)
        self.assertEqual(second.status, 409, second.body)


class InterruptionTests(HoldProofTestBase):
    def test_release_during_walk_interrupts_even_if_reclamped(self):
        page = self.open_first()
        page = self.grip(page, 'c1').body
        page = self.start_walk(page, 'w1').body
        page = self.release(page, 'c2').body       # 走线中实解
        page = self.grip(page, 'c3').body          # 同位重夹，仍是中断
        page = self.finish_walk(page, 'w2').body

        data = self.status_json(1)
        self.assertEqual(data['status'], INTERRUPTED, data)
        refused = self.browser.post('/hold-proof/issue', {'attempt': 1})
        self.assertEqual(refused.status, 409)
        self.assertIn('中断', refused.body)
        # 拒签回显现况且不出件。
        self.assertNotIn('data-number', refused.body)

    def test_pending_release_does_not_break_continuous_hold(self):
        page = self.open_first()
        page = self.grip(page, 'c1').body
        page = self.start_walk(page, 'w1').body
        # 夹台暂缓解夹：只有待办，没有实解实记。
        queued = self.clamp_browser.post('/release-pending', {'operation': 'c9', 'subject': '1:c[0]'})
        self.assertEqual(queued.status, 200, queued.body)
        state = json.loads(self.clamp_browser.get('/state').body)
        self.assertEqual(state['release_pending'], {'operation': 'c9', 'subject': '1:c[0]'})
        page = self.finish_walk(page, 'w2').body
        data = self.status_json(1)
        self.assertEqual(data['status'], ELIGIBLE, data)
        # 核定签页后再办实解，待办改报已解夹。
        issued = self.browser.post('/hold-proof/issue', {'attempt': 1})
        self.assertEqual(issued.status, 201, issued.body)
        actual_release = self.clamp_browser.post('/record',
                                                 {'operation': 'c9', 'action': 'release', 'subject': '1:c[0]'})
        self.assertEqual(actual_release.status, 200, actual_release.body)
        state = json.loads(self.clamp_browser.get('/state').body)
        self.assertIsNone(state['release_pending'])

    def test_missing_evidence_is_waiting_and_refused(self):
        page = self.open_first()
        page = self.grip(page, 'c1').body
        # 只在夹台起步，校样桌实走依据馆台未办理，无法另行查实。
        self.assertEqual(self.status_json(1)['status'], WAITING)
        refused = self.browser.post('/hold-proof/issue', {'attempt': 1})
        self.assertEqual(refused.status, 409)
        self.assertIn('欠证', refused.body)


class CancellationAndCrossUseTests(HoldProofTestBase):
    def test_cancel_then_reopen_ignores_late_and_foreign_evidence(self):
        first = self.open_first()
        first = self.grip(first, 'c1').body
        first = self.release(first, 'c2').body   # 取消前夹台实解，两台实况各自结清
        cancelled = self.browser.post('/hold-proof/cancel', {'attempt': 1})
        self.assertEqual(cancelled.status, 201, cancelled.body)
        self.assertEqual(self.status_json(1)['status'], CANCELLED)
        # 取消后旧台端动作回件迟到，不改变资格。
        late = self.walk_browser.post('/record', {'operation': 'w1', 'action': 'start',
                                                  'subject': '1:r-c'})
        self.assertEqual(late.status, 200)
        late_finish = self.walk_browser.post('/record', {'operation': 'w2', 'action': 'finish',
                                                          'subject': '1:r-c'})
        self.assertEqual(late_finish.status, 200)
        self.assertEqual(self.status_json(1)['status'], CANCELLED)

        # 同一原样另开，使用新联测号。
        reopened = self.open_attempt(sample=1)
        self.assertEqual(reopened.status, 201, reopened.body)
        self.assertEqual(self.status_json(2)['status'], WAITING)
        # 另一张普通试样（#2）的同线路实据不能串用（先完整走完，落在另一对象上）。
        foreign_start = self.walk_browser.post('/record', {'operation': 'w9', 'action': 'start',
                                                            'subject': '2:r-c'})
        self.assertEqual(foreign_start.status, 200)
        foreign_finish = self.walk_browser.post('/record', {'operation': 'w10', 'action': 'finish',
                                                             'subject': '2:r-c'})
        self.assertEqual(foreign_finish.status, 200)
        self.assertEqual(self.status_json(2)['status'], WAITING)

        # 新尝试取得自己的整程依据后可签。
        page = self.browser.get('/hold-proof', attempt=2).body
        page = self.grip(page, 'c4').body
        page = self.start_walk(page, 'w3').body
        page = self.finish_walk(page, 'w4').body
        self.assertEqual(self.status_json(2)['status'], ELIGIBLE)
        issued = self.browser.post('/hold-proof/issue', {'attempt': 2})
        self.assertEqual(issued.status, 201)
        self.assertIn('data-number="1"', issued.body)

    def test_operation_reused_with_different_params_is_conflict(self):
        page = self.open_first()
        page = self.grip(page, 'c1').body
        wrong = self.station_submit(page, 'release', 'c1')  # 同号异参：c1 已是 grip
        self.assertEqual(wrong.status, 409, wrong.body)

    def test_subject_mismatch_is_rejected(self):
        # 联测 #1 属于试样 #1，提交 #2 的现场对象须被拒。
        page = self.open_first()
        form = self.station_form(page, 'grip')
        payload = dict(form.hidden, operation='c1', subject='2:c[0]')
        reply = self.browser.post(form.action, payload)
        self.assertEqual(reply.status, 422, reply.body)

    def test_ordinary_samples_still_issued_and_fetchable(self):
        for number in (1, 2):
            reply = self.browser.get('/sample', number=number)
            self.assertEqual(reply.status, 200)
            self.assertIn(f'data-number="{number}"', reply.body)


class ValidationTests(HoldProofTestBase):
    def test_unknown_sample_route_and_endpoint(self):
        self.assertEqual(self.open_attempt(sample=99).status, 404)
        self.assertEqual(self.open_attempt(route='missing').status, 422)
        # s 不在 r-c 路线上；r-c 只经过 r 与 c。
        self.assertEqual(self.open_attempt(lead='s', side='0').status, 422)
        self.assertEqual(self.open_attempt(lead='zzz', side='0').status, 422)
        self.assertEqual(self.open_attempt(side='2').status, 422)

    def test_unknown_attempt_and_receipt_are_404(self):
        self.assertEqual(self.browser.get('/hold-proof', attempt=99).status, 404)
        self.assertEqual(self.browser.get('/hold-proof/receipt.json', number=99).status, 404)


class ReplyGateRetryTests(HoldProofTestBase):
    def setUp(self):
        # 独立搭建：夹台正常，校样桌带 ReplyGate，馆台指向二者。
        self.folder = TemporaryDirectory(prefix='hold-gate-')
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        self.hall_db = root / 'hall.db'
        originals(self.hall_db)
        from field_stations import ReplyGate
        self.gate = ReplyGate(lambda method, route, fields: fields.get('operation') == 'g2',
                              drop=True)
        self.clamp_server, self.clamp_browser = serve_station('clamp', root / 'clamp.db')
        self.addCleanup(self.clamp_server.shutdown)
        self.addCleanup(self.clamp_server.server_close)
        gated = open_station('walk', root / 'walk.db', 0, gate=self.gate)
        self.gate_thread = Thread(target=gated.serve_forever,
                                  kwargs={'poll_interval': 0.02}, daemon=True)
        self.gate_thread.start()
        self.gate_server = gated
        self.walk_browser = Browser(gated.server_port)
        self.addCleanup(self.gate_server.shutdown)
        self.addCleanup(self.gate_server.server_close)
        import web.server as server_module
        self._old_gateway = server_module.HOLD_GATEWAY
        server_module.HOLD_GATEWAY = StationGateway(
            StationClient(self.clamp_browser.base), StationClient(self.walk_browser.base))
        self.addCleanup(lambda: setattr(server_module, 'HOLD_GATEWAY', self._old_gateway))
        self.http = open_server(self.hall_db, 0)
        self.thread = Thread(target=self.http.serve_forever,
                             kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_hall)
        self.browser = Browser(self.http.server_port)

    def test_lost_finish_reply_same_operation_replays_to_same_record(self):
        page = self.open_first()
        page = self.grip(page, 'c1').body
        page = self.start_walk(page, 'w1').body
        # 完成动作在台端落库但回件被截失。
        from urllib.error import URLError
        form = self.station_form(page, 'finish')
        with self.assertRaises((URLError, ConnectionError, OSError)):
            self.browser.post(form.action, dict(form.hidden, operation='g2'))
        self.assertTrue(self.gate.arrived.wait(3))
        self.gate.resume.set()
        # 台端已记录完成。
        walk_state = json.loads(self.walk_browser.get('/state').body)
        self.assertEqual([item['action'] for item in walk_state['events']], ['start', 'finish'])
        # 馆台尚未观测到完成，仍是欠证。
        self.assertEqual(self.status_json(1)['status'], WAITING)
        # 同号重投：台端回同一实记，馆台补记，资格转为可签。
        page = self.browser.get('/hold-proof', attempt=1).body
        retry = self.finish_walk(page, 'g2')
        self.assertEqual(retry.status, 201, retry.body)
        data = self.status_json(1)
        self.assertEqual(data['status'], ELIGIBLE, data)
        # 校样桌只有两条实记，重投没有产生重复。
        walk_state = json.loads(self.walk_browser.get('/state').body)
        self.assertEqual(len(walk_state['events']), 2)
        issued = self.browser.post('/hold-proof/issue', {'attempt': 1})
        self.assertEqual(issued.status, 201)
        receipt = json.loads(self.browser.get('/hold-proof/receipt.json', number=1).body)
        self.assertEqual(receipt['walk']['cycle'], 1)


if __name__ == '__main__':
    unittest.main()
