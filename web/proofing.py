import json

from drawing.store import DrawingStore, transaction
from junctions.confirmation import build_current_proof, confirm_restoration, open_change
from junctions.history import JunctionStore, assignment_from_record, assignment_to_record
from web.specimen import submit_issue
from web.views import form, hidden, link, number, page, required, text


def choice_label(assignment):
    return '；'.join(f'{endpoint.lead}[{endpoint.side}] → {node}' for endpoint, node in assignment) or '原引线归位'


def render_proof(drawing, change, proof, receipt, *, status=200, message=None, prior=None):
    content = link('返回展图', '/drawing', drawing=drawing)
    content += f'<p>暂并 #{change}，所阅版 {proof.revision}</p>'
    if message:
        content += f'<p id="proof-message" role="status">{text(message)}</p>'
    if prior is not None:
        content += f'<p id="prior-choice">原选择：{text(choice_label(prior))}</p>'
    if not proof.options:
        content += '<h2>无合法接法</h2><ul>'
        content += ''.join(f'<li>{text(finding.text)}</li>' for finding in proof.findings) + '</ul>'
        return page('撤并校样', content, status)
    controls = hidden('drawing', drawing) + hidden('change', change) + hidden('proof', receipt.number)
    controls += '<fieldset><legend>选择一套完整接法</legend>'
    for choice in proof.options:
        value = json.dumps(assignment_to_record(choice), ensure_ascii=False, separators=(',', ':'))
        controls += (f'<label><input type="radio" name="choice" value="{text(value)}" required> '
                     f'{text(choice_label(choice))}</label>')
    controls += ('</fieldset><button name="mode" value="confirm">确认接法</button>'
                 '<button name="mode" value="issue">确认并出样</button>')
    return page('撤并校样', content + form('/confirm', controls), status)


def open_proof(db, drawing, change_number):
    with transaction(db):
        history = JunctionStore(db)
        change = open_change(history, drawing, change_number)
        current = DrawingStore(db).current(drawing)
        proof = build_current_proof(db, current, change)
        receipt = history.remember_proof(change, proof) if proof.options else None
        return proof, receipt


def show_proof(db, fields):
    drawing, change = required(fields, 'drawing'), number(fields, 'change')
    proof, receipt = open_proof(db, drawing, change)
    return render_proof(drawing, change, proof, receipt)


def submit_confirmation(db, fields):
    drawing, change = required(fields, 'drawing'), number(fields, 'change')
    mode = required(fields, 'mode')
    if mode not in ('confirm', 'issue'):
        raise ValueError('未知确认动作')
    receipt_number = number(fields, 'proof', optional=True)
    choice = None
    if 'choice' in fields:
        try:
            choice = assignment_from_record(json.loads(fields['choice']))
        except ValueError:
            choice = None
    with transaction(db):
        result = confirm_restoration(db, drawing, change, receipt_number, choice)
        if result.status == 'stale-selection':
            return render_proof(drawing, change, result.current_proof, result.receipt, status=409,
                                message='原选在现图已失效，请重新选择。', prior=result.chosen)
        if result.status == 'invalid-selection':
            return render_proof(drawing, change, result.current_proof, result.receipt, status=422,
                                message='请选择原校样中的一套完整接法。')
        if mode == 'issue':
            return submit_issue(db, {'drawing': drawing, 'revision': str(result.revision.number),
                                     'confirmation': str(result.confirmation.number), 'source': '撤并校样确认并出样'})
        confirmed = result.confirmation
        action = (hidden('drawing', drawing) + hidden('revision', confirmed.revision)
                  + hidden('confirmation', confirmed.number) + '<label>签发出处 '
                  '<input name="source" value="撤并校样后出样" required></label><button>签发试样</button>')
        content = f'<p id="confirmation" data-number="{confirmed.number}">{text(choice_label(result.chosen))}</p>'
        content += link('打开恢复版', '/drawing', drawing=drawing, revision=confirmed.revision)
        return page('撤并已确认', content + form('/issue', action), 201)
