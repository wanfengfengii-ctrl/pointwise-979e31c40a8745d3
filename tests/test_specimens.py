import json

from specimens.archive import SampleArchive
from tests.fixtures import WorkbenchTest


class SpecimenTests(WorkbenchTest):
    def confirm_only(self, drawing, change, index):
        proof = self.proof_form(drawing, change)
        selection = proof.payload(index, 'confirm')
        result = self.browser.post(proof.action, selection)
        self.assertEqual(result.status, 201, result.body)
        self.assertEqual(self.state(drawing)[4], ())
        return self.form_at(result, '/issue')

    def test_reopen_returns_original_print_view_and_provenance(self):
        change = self.prepare('hall')
        form = self.confirm_only('hall', change, 1)
        issued = self.browser.post(form.action, dict(form.hidden, source='榆桥制作台'))
        self.assertEqual(issued.status, 201, issued.body)
        number, = self.state('hall')[4]
        original = self.browser.get('/sample', number=number)
        self.assertEqual(original.status, 200)
        self.assertEqual(original.body, issued.body)
        for content in ('榆桥入口厅', 'p · 引线 p · B → X', 'p[0] → B', 'q[0] → A', '榆桥制作台', '原校样 #'):
            self.assertIn(content, original.body)
        with self.db() as db:
            frozen = SampleArchive(db).find(number)
        self.edit('hall', {'op': 'title', 'title': '事后标题'})
        self.edit('hall', {'op': 'move_end', 'id': 'p', 'side': 0, 'node': 'A'})
        self.restart()
        reread = self.browser.get('/sample', number=number)
        self.assertEqual(reread.status, 200)
        self.assertEqual(reread.body, original.body)
        with self.db() as db:
            self.assertEqual(SampleArchive(db).find(number), frozen)
        self.assertEqual(self.current('hall').lead_map()['p'].start, 'A')
        self.assertEqual(self.current('hall').title, '事后标题')
        missing = self.browser.get('/sample', number=number + 1)
        self.assertEqual(missing.status, 404)
        self.assertIn('不存在', missing.body)

    def test_empty_and_pending_drawing_cannot_issue(self):
        document = json.dumps({'title': '空展图', 'nodes': [], 'leads': []})
        empty = self.browser.post('/import', {'drawing': 'empty', 'document': document})
        self.assertEqual(empty.status, 201)
        self.assertIn('本版无具名路线', self.browser.get('/inspect', drawing='empty').body)
        before_empty = self.state('empty')
        refused = self.issue('empty', 1)
        self.assertEqual(refused.status, 422)
        self.assertIn('空图不能出样', refused.body)
        self.assertEqual(self.state('empty'), before_empty)
        self.import_sample('hall')
        form = self.confirm_only('hall', self.merge('hall'), 0)
        first = self.browser.post(form.action, dict(form.hidden, source='第一张原件'))
        self.assertEqual(first.status, 201, first.body)
        old_confirmation, = self.state('hall')[3]
        old_sample, = self.state('hall')[4]
        self.merge('hall')
        current = self.current('hall')
        before = self.state('hall')
        for confirmation, reason in [(None, '未完成校样'), (old_confirmation, '不属于待签图版')]:
            refusal = self.issue('hall', current.number, confirmation)
            self.assertEqual(refusal.status, 422)
            self.assertIn(reason, refusal.body)
            self.assertEqual(self.state('hall'), before)
        self.assertEqual(self.browser.get('/sample', number=old_sample).body, first.body)
