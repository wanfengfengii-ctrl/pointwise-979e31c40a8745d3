from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from drawing.store import DrawingStore
from junctions.history import JunctionStore, assignment_to_record
from specimens.archive import SampleArchive
from web.proofing import open_proof


def connection_pairs(assignment):
    return {f'{endpoint.lead}[{endpoint.side}]': node for endpoint, node in assignment}


def run_demo(initialize, connect, dispatch):
    with TemporaryDirectory(prefix='tactile-demo-') as folder:
        path = Path(folder) / 'gallery.sqlite3'
        initialize(path)
        drawing = 'gallery'
        with closing(connect(path)) as db:
            store = DrawingStore(db)

            def post(endpoint, **fields):
                result = dispatch(db, 'POST', endpoint, dict(fields, drawing=drawing))
                if result.status != 201:
                    raise RuntimeError(f'{endpoint} 未完成，HTTP {result.status}')
                return result

            def edit(command):
                return post('/edit', base=str(store.current(drawing).number), command=json.dumps(command))

            post('/merge', base='1', left='A', right='B', junction='J', name='试排接处')
            edit({'op': 'add_lead', 'id': 'p', 'name': '新引线 p', 'start': 'J', 'end': 'X'})
            edit({'op': 'add_lead', 'id': 'q', 'name': '新引线 q', 'start': 'J', 'end': 'Y'})
            edit({'op': 'put_route', 'id': 'p-q', 'name': '新引线校核', 'start': 'X', 'leads': ['p', 'q']})
            post('/observe', revision=str(store.current(drawing).number), route='p-q', at='J',
                 left='["p",0]', right='["q",0]', relation='different', source='上午触读检查')
            change = JunctionStore(db).active_change(drawing)
            proof, receipt = open_proof(db, drawing, change.number)
            expected = [{'p[0]': 'A', 'q[0]': 'B'}, {'p[0]': 'B', 'q[0]': 'A'}]
            actual = [connection_pairs(choice) for choice in proof.options]
            if actual != expected:
                raise RuntimeError(f'校样候选与手算不符 {actual}')
            post('/confirm', change=str(change.number), proof=str(receipt.number), mode='issue',
                 choice=json.dumps(assignment_to_record(proof.options[1])))
            archive = SampleArchive(db)
            sample_number, = archive.numbers_for_drawing(drawing)
            official = store.current(drawing).lead_map()
            if (official['p'].start, official['q'].start) != ('B', 'A'):
                raise RuntimeError('现图未采用第二套接法')
            edit({'op': 'title', 'title': '下午工作图'})
        initialize(path)
        with closing(connect(path)) as db:
            sample = SampleArchive(db).find(sample_number)
            print_page = dispatch(db, 'GET', '/sample', {'number': str(sample_number)})
            downstream = connection_pairs(sample.confirmation.choice)
            if downstream != expected[1] or print_page.status != 200 or '下午工作图' in print_page.body:
                raise RuntimeError('重开后试样未返回签发原件')
            evidence = {'case_id': 'v4', 'input': {'ends': ['p[0]', 'q[0]'], 'destinations': ['A', 'B'],
                                                   'relation': 'different', 'selected': 2},
                        'expected': expected, 'actual': actual, 'downstream_expected': expected[1],
                        'downstream_actual': downstream,
                        'code_paths': ['junctions/proposals.py', 'junctions/confirmation.py', 'specimens/archive.py'],
                        'oracle': '两个线端分别试 A/ B，手算排除 A/A 与 B/B；试样须采用第二套。'}
            print(f'试样 #{sample.number}，{sample.revision.title}，p[0] 接 B，q[0] 接 A。')
            print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, separators=(',', ':')))
