from inspection.observations import ObservationStore, applicable_observations
from tests.fixtures import WorkbenchTest


class JunctionTests(WorkbenchTest):
    def test_immediate_restoration_keeps_both_end_owners(self):
        self.import_sample('hall')
        change = self.merge('hall')
        record = self.active('hall')
        origins = {(endpoint.lead, endpoint.side): node for endpoint, node in record.origins}
        self.assertEqual((origins['e', 0], origins['e', 1]), ('A', 'B'))
        e = self.current('hall').lead_map()['e']
        self.assertEqual((e.start, e.end), ('J', 'J'))
        proof = self.proof_form('hall', change)
        self.assertEqual(proof.choices, ['[]'])
        result = self.browser.post(proof.action, proof.payload(0, 'confirm'))
        self.assertEqual(result.status, 201, result.body)
        current = self.current('hall')
        endpoints = {lead.id: (lead.start, lead.end) for lead in current.leads}
        self.assertEqual(endpoints, {'c': ('A', 'Z'), 'e': ('A', 'B'), 'r': ('A', 'X'), 's': ('B', 'Y')})
        self.assertEqual(current.route_map()['right'].start, 'B')
        self.assertIsNone(self.active('hall'))
        self.assertEqual(len(self.state('hall')[3]), 1)
        self.assertEqual(self.state('hall')[4], ())

    def test_restoration_keeps_edits_and_removed_lead_evidence(self):
        self.import_sample('hall')
        self.observe('hall', 'r-c', 'A', ['r', 0], ['c', 0], 'same', '原扶边核校')
        change = self.merge('hall')
        self.edit('hall', {'op': 'remove_lead', 'id': 'c'})
        self.edit('hall', {'op': 'add_lead', 'id': 'd', 'name': '独立新线', 'start': 'X', 'end': 'Z'})
        self.edit('hall', {'op': 'move_end', 'id': 's', 'side': 1, 'node': 'Z'})
        proof = self.proof_form('hall', change)
        result = self.browser.post(proof.action, proof.payload(0, 'confirm'))
        self.assertEqual(result.status, 201, result.body)
        revision = self.current('hall')
        self.assertEqual({lead.id: (lead.start, lead.end) for lead in revision.leads},
                         {'d': ('X', 'Z'), 'e': ('A', 'B'), 'r': ('A', 'X'), 's': ('B', 'Z')})
        with self.db() as db:
            facts = ObservationStore(db).list_for_drawing('hall')
        self.assertEqual([(fact.revision, fact.right.lead, fact.source) for fact in facts], [(1, 'c', '原扶边核校')])
        self.assertEqual(applicable_observations(revision, facts), ())
        inspect = self.browser.get('/inspect', drawing='hall')
        self.assertIn('原扶边核校（历史依据）', inspect.body)
        self.assertIn('线 c，引线缺失', inspect.body)

    def test_reused_lead_number_has_new_end_identity(self):
        self.import_sample('hall')
        self.observe('hall', 'r-c', 'A', ['c', 0], ['r', 0], 'same', '旧线依据')
        change = self.merge('hall')
        self.edit('hall', {'op': 'remove_lead', 'id': 'c'})
        self.edit('hall', {'op': 'add_lead', 'id': 'c', 'name': '另制扶边', 'start': 'J', 'end': 'Z'})
        form = self.proof_form('hall', change)
        self.assertEqual(len(form.choices), 2)
        reply = self.browser.post(form.action, form.payload(1, 'confirm'))
        self.assertEqual(reply.status, 201, reply.body)
        self.assertEqual(self.current('hall').lead_map()['c'].start, 'B')
        self.assertIn('旧线依据（历史依据）', self.browser.get('/inspect', drawing='hall').body)

    def test_invalid_merge_pair_preserves_head_and_records(self):
        self.import_sample('hall')
        before = self.state('hall')
        for left, right, junction in [('A', 'A', 'J'), ('A', 'unknown', 'J'), ('A', 'B', 'X')]:
            with self.subTest(left=left, right=right, junction=junction):
                reply = self.browser.post('/merge', {'drawing': 'hall', 'base': 1, 'left': left, 'right': right,
                                                     'junction': junction, 'name': '无效试排'})
                self.assertEqual(reply.status, 422)
                self.assertEqual(self.state('hall'), before)
        with self.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM junction_changes WHERE drawing = ?', ('hall',)).fetchone()[0], 0)
