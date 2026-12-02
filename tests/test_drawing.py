import json

from drawing.revisions import revision_to_record
from inspection.routes import trace_route
from tests.fixtures import WorkbenchTest


class DrawingTests(WorkbenchTest):
    def test_same_name_and_fixed_read(self):
        self.import_sample('hall')
        original = self.current('hall')
        self.assertEqual([(node.id, node.name) for node in original.nodes[:2]], [('A', '入口'), ('B', '入口')])
        report = self.browser.get('/inspect', drawing='hall', revision=1)
        self.assertEqual(report.status, 200)
        self.assertIn('r: X → A', report.body)
        self.assertIn('s: B → Y', report.body)
        self.edit('hall', {'op': 'rename_node', 'id': 'A', 'name': '左入口'})
        self.edit('hall', {'op': 'title', 'title': '下午图'})
        old = self.browser.get('/drawing', drawing='hall', revision=1)
        self.assertIn('<h1>榆桥入口厅</h1>', old.body)
        self.assertIn('A · 入口', old.body)
        self.assertNotIn('左入口', old.body)
        self.assertEqual(self.current('hall').node_map()['B'].name, '入口')

    def test_reverse_and_first_real_break(self):
        self.import_sample('side', 'broken-route.json')
        report = self.browser.get('/inspect', drawing='side')
        self.assertEqual(report.status, 200)
        self.assertIn('可达接点 A、X', report.body)
        self.assertIn('back: A → X', report.body)
        self.assertIn('parallel: X → A', report.body)
        self.assertIn('walk 第 2 段，点 X，线 cut，引线不接此点', report.body)
        revision = self.current('side')
        trace = trace_route(revision, revision.route_map()['walk'])
        self.assertEqual((trace.steps[0].entry.side, trace.steps[0].exit.side), (1, 0))
        self.assertEqual((trace.gap.position, trace.gap.lead), (2, 'cut'))

    def test_bad_import_and_edits_leave_no_partial_revision(self):
        self.import_sample('hall')
        before = self.state('hall')
        document = {'title': '半成草图', 'nodes': [{'id': 'A', 'name': '入口'}, {'id': 'X', 'name': '墙'}],
                    'leads': [{'id': 'ok', 'name': '有效段', 'start': 'A', 'end': 'X'},
                              {'id': 'bad', 'name': '无效段', 'start': 'X', 'end': 'missing'}]}
        response = self.browser.post('/import', {'drawing': 'hall', 'base': 1, 'document': json.dumps(document)})
        self.assertEqual(response.status, 422)
        self.assertIn('bad[1] 引用缺失接点 missing', response.body)
        self.assertEqual(self.state('hall'), before)
        rejected = [{'op': 'remove_lead', 'id': 'ghost'}, {'op': 'move_end', 'id': 'r', 'side': 0, 'node': 'missing'}]
        for command in rejected:
            with self.subTest(command=command):
                response = self.browser.post('/edit', {'drawing': 'hall', 'base': 1, 'command': json.dumps(command)})
                self.assertEqual(response.status, 422)
                self.assertEqual(self.state('hall'), before)
        self.edit('hall', {'op': 'title', 'title': '正式更名'})
        after = self.state('hall')
        response = self.other.post('/edit', {'drawing': 'hall', 'base': 1, 'command': '{"op":"title","title":"旧表单"}'})
        self.assertEqual(response.status, 409)
        self.restart()
        self.assertEqual(self.state('hall'), after)
        old = self.browser.get('/drawing', drawing='hall', revision=1)
        self.assertIn('<h1>榆桥入口厅</h1>', old.body)

    def test_unknown_observation_lead_is_rejected(self):
        self.import_sample('hall')
        fields = {'drawing': 'hall', 'revision': 1, 'route': 'r-c', 'at': 'A', 'left': '["r",0]',
                  'right': '["unknown",0]', 'relation': 'same', 'source': '误填线号'}
        response = self.browser.post('/observe', fields)
        self.assertEqual(response.status, 422)
        self.assertIn('未知引线 unknown', response.body)
        self.assertNotIn('误填线号', self.browser.get('/inspect', drawing='hall').body)

    def test_demo_seed_survives_repeated_initialization(self):
        initial = self.state('gallery')
        self.assertEqual(initial[0], 1)
        self.assertEqual(len(initial[1]), 1)
        self.edit('gallery', {'op': 'title', 'title': '已编辑的演示厅'})
        self.import_sample('user', 'broken-route.json')
        self.edit('user', {'op': 'title', 'title': '用户保留图'})
        before = {key: self.state(key) for key in ('gallery', 'user')}
        self.restart()
        self.restart()
        after = {key: self.state(key) for key in before}
        self.assertEqual(after, before)
        self.assertEqual(revision_to_record(self.current('gallery'))['title'], '已编辑的演示厅')
        self.assertIn('用户保留图', self.browser.get('/drawing', drawing='user').body)
