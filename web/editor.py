from drawing.edits import DrawingEdit, edit_drawing
from drawing.importer import import_drawing
from drawing.nodes import Node
from drawing.store import DrawingStore
from junctions.history import JunctionStore
from junctions.merges import merge_junctions
from specimens.archive import SampleArchive
from web.views import form, hidden, input_field, link, number, page, required, select_field, text


def import_form(drawing='', base=None):
    details = input_field('drawing', '展图号', drawing)
    if base is not None:
        details += hidden('base', base)
    details += ('<label>展图 JSON <textarea name="document" required '
                'placeholder=\'{"title":"厅图","nodes":[],"leads":[]}\'></textarea></label>')
    return form('/import', details + '<button>导入展图</button>')


def drawing_content(revision):
    points = ''.join(f'<li>{text(node.id)} · {text(node.name)}</li>' for node in revision.nodes)
    leads = ''.join(f'<li>{text(lead.id)} · {text(lead.name)} · {text(lead.start)} → {text(lead.end)}</li>'
                    for lead in revision.leads)
    return (f'<p id="revision" data-revision="{revision.number}">展图 {text(revision.drawing)}，'
            f'版 {revision.number}，{text(revision.source)}</p>'
            f'<h2>接点</h2><ul>{points}</ul><h2>引线</h2><ul>{leads}</ul>')


def show_editor(db, fields, status=200):
    store = DrawingStore(db)
    drawing = fields.get('drawing')
    if drawing is None:
        drawings = ''.join(f'<li>{link(key, "/drawing", drawing=key)}</li>' for key in store.drawing_ids())
        return page('展图与导入', f'<ul>{drawings}</ul>{import_form()}')
    current = store.current(drawing)
    selected = number(fields, 'revision', optional=True)
    revision = current if selected is None else store.get_revision(drawing, selected)
    content = drawing_content(revision)
    content += link('路线核校', '/inspect', drawing=drawing, revision=revision.number)
    versions = ' '.join(link(f'版 {version}', '/drawing', drawing=drawing, revision=version)
                        for version in store.revision_numbers(drawing))
    content += f'<h2>固定图版</h2><p>{versions}</p>'
    archived = SampleArchive(db).numbers_for_drawing(drawing)
    if archived:
        links = ' '.join(link(f'试样 #{item}', '/sample', number=item) for item in archived)
        content += f'<h2>已签试样</h2><p>{links}</p>'
    if revision.number != current.number:
        return page(revision.title, content + link('回到现图', '/drawing', drawing=drawing), status)
    identity = hidden('drawing', drawing) + hidden('base', current.number)
    edit = ('<label>编辑命令 JSON <textarea name="command" required '
            'placeholder=\'{"op":"title","title":"新入口"}\'></textarea></label>')
    content += f'<h2>编辑现图</h2>{form("/edit", identity + edit + "<button>保存编辑</button>")}'
    change = JunctionStore(db).active_change(drawing)
    if change:
        proof = link(f'打开撤并校样 #{change.number}', '/proof', drawing=drawing, change=change.number)
        content += f'<h2>在办暂并</h2><p>{proof}</p>'
    else:
        if len(current.nodes) >= 2:
            options = [(node.id, f'{node.id} · {node.name}') for node in current.nodes]
            merge = select_field('left', '第一个原接点', options) + select_field('right', '第二个原接点', options)
            merge += input_field('junction', '暂并接点号') + input_field('name', '暂并接点名')
            content += f'<h2>暂并试排</h2>{form("/merge", identity + merge + "<button>暂并</button>")}'
        content += f'<details><summary>重新导入现图</summary>{import_form(drawing, current.number)}</details>'
    return page(revision.title, content, status)


def submit_import(db, fields):
    drawing = required(fields, 'drawing')
    import_drawing(db, drawing, required(fields, 'document'), number(fields, 'base', optional=True))
    return show_editor(db, {'drawing': drawing}, 201)


def submit_edit(db, fields):
    drawing = required(fields, 'drawing')
    edit = DrawingEdit.from_json(required(fields, 'command'))
    edit_drawing(db, drawing, number(fields, 'base'), edit)
    return show_editor(db, {'drawing': drawing}, 201)


def submit_merge(db, fields):
    drawing = required(fields, 'drawing')
    junction = Node(required(fields, 'junction'), required(fields, 'name'))
    merge_junctions(db, drawing, number(fields, 'base'), required(fields, 'left'), required(fields, 'right'), junction)
    return show_editor(db, {'drawing': drawing}, 201)
