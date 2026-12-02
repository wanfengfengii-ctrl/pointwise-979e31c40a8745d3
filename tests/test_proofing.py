import json

from specimens.archive import SampleArchive
from tests.fixtures import Forms, WorkbenchTest, simple_choices


OPTIONS = [{'p[0]': 'A', 'q[0]': 'B'}, {'p[0]': 'B', 'q[0]': 'A'}]


class ProofingTests(WorkbenchTest):
    def assert_issued_choice(self, drawing, reply, expected):
        self.assertEqual(reply.status, 201, reply.body)
        self.assertIsNone(self.active(drawing))
        current = self.current(drawing)
        leads = current.lead_map()
        actual = {'p[0]': leads['p'].start, 'q[0]': leads['q'].start}
        self.assertEqual(actual, expected)
        self.assertEqual((leads['p'].end, leads['q'].end), ('X', 'Y'))
        number, = self.state(drawing)[4]
        frozen = self.browser.get('/sample', number=number)
        self.assertEqual(frozen.status, 200)
        self.assertEqual(frozen.body, reply.body)
        for endpoint, node in expected.items():
            self.assertIn(f'{endpoint} → {node}', frozen.body)
        with self.db() as db:
            sample = SampleArchive(db).find(number)
        downstream = {f'{endpoint.lead}[{endpoint.side}]': node for endpoint, node in sample.confirmation.choice}
        self.assertEqual(downstream, expected)
        self.assertEqual(sample.revision, current)
        self.assertEqual(len(self.state(drawing)[3]), 1)
        return downstream

    def test_form_round_trip_both_complete_choices(self):
        for index, expected in enumerate(OPTIONS):
            with self.subTest(index=index):
                drawing = f'form-{index}'
                change = self.prepare(drawing)
                context = self.browser.get('/inspect', drawing=drawing, route='p-q', at='J')
                self.assertIn('p[0]', context.body)
                self.assertIn('q[0]', context.body)
                self.assertNotIn('p[1]', context.body)
                offered = self.proof_form(drawing, change)
                actual = simple_choices(offered)
                self.assertEqual(actual, OPTIONS)
                reply = self.browser.post(offered.action, offered.payload(index, 'issue'))
                downstream = self.assert_issued_choice(drawing, reply, expected)
                if index == 1:
                    evidence = {'case_id': 'v4.form_round_trip',
                                'input': {'ends': ['p[0]', 'q[0]'], 'destinations': ['A', 'B'],
                                          'relation': 'different', 'selected': 2},
                                'expected': OPTIONS, 'actual': actual, 'downstream_expected': expected,
                                'downstream_actual': downstream,
                                'code_paths': ['junctions/proposals.py', 'web/proofing.py',
                                               'junctions/confirmation.py', 'specimens/issue.py'],
                                'oracle': '手算排除同接两项。选择网页上第二套，正式图与试样均应采用 B、A。'}
                    print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, separators=(',', ':')))

    def test_incomplete_and_unoffered_combinations_are_rejected(self):
        change = self.prepare('hall')
        offered = self.proof_form('hall', change)
        before = self.state('hall')
        data = offered.payload(0, 'issue')
        full = json.loads(data['choice'])
        missing_choice = dict(data)
        del missing_choice['choice']
        illegal = [full[0], [*full[1][:3], 'A']]
        requests = [dict(data, choice=json.dumps(full[:1])), missing_choice, dict(data, choice=json.dumps(illegal))]
        for incomplete in requests:
            with self.subTest(request=incomplete):
                response = self.browser.post(offered.action, incomplete)
                self.assertEqual(response.status, 422, response.body)
                self.assertIn('一套完整接法', response.body)
                self.assertEqual(self.state('hall'), before)

    def test_contradictory_facts_are_retained(self):
        orders = [('same', 'different'), ('different', 'same')]
        for index, (first, second) in enumerate(orders):
            with self.subTest(first=first):
                drawing = f'conflict-{index}'
                change = self.prepare(drawing, relation=None)
                self.observe(drawing, 'p-r', 'J', ['p', 0], ['r', 0], first, '第一条依据')
                offered = self.proof_form(drawing, change)
                self.observe(drawing, 'p-r', 'J', ['p', 0], ['r', 0], second, '第二条依据', self.other)
                before = self.state(drawing)
                response = self.browser.get('/proof', drawing=drawing, change=change)
                self.assertEqual(response.status, 200)
                for label in ('无合法接法', '第一条依据', '第二条依据', 'p[0]', 'r[0]', '同接', '分接'):
                    self.assertIn(label, response.body)
                self.assertFalse(any(form.action == '/confirm' for form in Forms(response.body).forms))
                stale = self.browser.post(offered.action, offered.payload(0, 'issue'))
                self.assertEqual(stale.status, 409, stale.body)
                self.assertIn('原选择：', stale.body)
                self.assertEqual(self.state(drawing), before)
                inspection = self.browser.get('/inspect', drawing=drawing)
                self.assertIn('第一条依据', inspection.body)
                self.assertIn('第二条依据', inspection.body)

    def test_related_observation_invalidates_old_choice_without_issuing(self):
        change = self.prepare('hall')
        offered = self.proof_form('hall', change)
        saved = offered.payload(1, 'issue')
        self.observe('hall', 'p-r', 'J', ['p', 0], ['r', 0], 'same', 'p 须与 A 原线同接', self.other)
        before = self.state('hall')
        reply = self.browser.post(offered.action, saved)
        self.assertEqual(reply.status, 409, reply.body)
        self.assertIn('原选择：p[0] → B；q[0] → A', reply.body)
        current = self.form_at(reply, '/confirm')
        self.assertEqual(simple_choices(current), OPTIONS[:1])
        self.assertEqual(self.state('hall'), before)
        self.assertEqual([self.current('hall').lead_map()[key].start for key in ('p', 'q')], ['J', 'J'])
        retry = self.browser.post(current.action, current.payload(0, 'issue'))
        self.assert_issued_choice('hall', retry, OPTIONS[0])

    def test_title_only_allows_either_old_choice(self):
        for index, expected in enumerate(OPTIONS):
            with self.subTest(index=index):
                drawing = f'title-{index}'
                change = self.prepare(drawing)
                offered = self.proof_form(drawing, change)
                saved = offered.payload(index, 'issue')
                self.edit(drawing, {'op': 'title', 'title': '新入口'}, self.other)
                result = self.browser.post(offered.action, saved)
                self.assert_issued_choice(drawing, result, expected)
                self.assertIn('<h2>新入口</h2>', result.body)
