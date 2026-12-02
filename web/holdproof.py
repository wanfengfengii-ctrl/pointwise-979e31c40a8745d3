from hold.client import StationUnavailable
from hold.domain import CANCELLED, ELIGIBLE, INTERRUPTED, ISSUED, WAITING
from hold.service import HoldConflict, HoldInput, HoldProofService
from hold.store import HoldProofStore
from specimens.archive import SampleArchive
from web.views import form, hidden, input_field, link, number, page, required, text


STATUS_CAPTION = {
    WAITING: '待核',
    INTERRUPTED: '已证中断',
    ELIGIBLE: '可签',
    CANCELLED: '已取消',
    ISSUED: '已签',
}


def service(db):
    from web.server import HOLD_GATEWAY
    return HoldProofService(db, HOLD_GATEWAY)


def render_station(view_station, role, caption):
    if not view_station['verified']:
        return f'<h3>{text(caption)}</h3><p data-station="{role}">台端暂不可达，实况未核实。</p>'
    active = view_station['active_cycle']
    active_text = '无在办实况' if active is None else f'在办任次 {active}'
    events = ''.join(
        f'<li>实记 #{item["seq"]}，任次 {item["cycle"]}，{text(item["action"])} {text(item["subject"])}</li>'
        for item in view_station['events']) or '<li>该对象尚无实记</li>'
    observed = ''.join(
        f'<li>操作号 {text(item["operation"])}：{text(item["action"])}，'
        f'馆台观测任次 {item["observed_cycle"]}，台端实记号 {item["recorded_seq"]}</li>'
        for item in view_station['observed']) or '<li>馆台尚未经此联测办理台端动作</li>'
    return (f'<h3>{text(caption)}</h3><p data-station="{role}" data-active="{text(active_text)}">'
            f'{text(active_text)}，对象 {text(view_station["subject"])}</p>'
            f'<p>台端实记：</p><ul>{events}</ul><p>本联测已办动作：</p><ul>{observed}</ul>')


def station_forms(view):
    attempt = view.attempt
    controls = []
    for role, subject, actions in (
            ('clamp', attempt.clamp_subject, (('grip', '实夹'), ('release', '实解'))),
            ('walk', attempt.walk_subject, (('start', '实际起步'), ('finish', '实际完成')))):
        for action, label in actions:
            content = (hidden('attempt', attempt.number) + hidden('station', role)
                       + hidden('action', action) + hidden('subject', subject)
                       + input_field('operation', '台端操作号')
                       + f'<button>{label}</button>')
            controls.append(form('/hold-proof/station', content))
    return ''.join(controls)


def render_attempt(view, *, message='', status=200):
    attempt = view.attempt
    caption = STATUS_CAPTION[view.status]
    content = link('返回工作台首页', '/')
    content += f'<p>联测号 <strong id="attempt-number">{attempt.number}</strong>，' \
               f'普通试样 #{attempt.sample}，状态 <strong id="hold-status" data-status="{view.status}">' \
               f'{text(caption)}</strong></p>'
    content += (f'<p>固定图版 {text(attempt.drawing)} 版 {attempt.revision}，'
                f'线端 <strong>{text(attempt.lead)}[{attempt.side}]</strong>，'
                f'路线 <strong>{text(attempt.route)}</strong></p>')
    content += f'<p id="hold-reason">{text(view.reason)}</p>'
    if message:
        content += f'<p role="status">{text(message)}</p>'
    content += render_station(view.clamp, 'clamp', '夹台实况')
    content += render_station(view.walk, 'walk', '校样桌实况')
    if view.trace is not None:
        steps = ' → '.join(f'{step.start} 沿 {step.lead} 到 {step.end}' for step in view.trace.steps)
        content += f'<h3>固定图版路线核验</h3><p>{text(steps)}（可走通）</p>'
    if attempt.status not in (CANCELLED, ISSUED):
        content += '<h3>现场办理（台端动作经此页提交，两台各记各的实记号）</h3>'
        content += station_forms(view)
        content += form('/hold-proof/issue', hidden('attempt', attempt.number)
                        + '<button>核定并签页</button>')
        content += form('/hold-proof/cancel', hidden('attempt', attempt.number)
                        + '<button>取消本联测</button>')
    elif attempt.status == ISSUED:
        content += f'<p>签页号 <strong>{view.number}</strong>，' \
                   + link('查看签页打印页', '/hold-proof/receipt', number=view.number) + '</p>'
    content += '<p>' + link('同口径 JSON 查验', '/hold-proof/status.json', attempt=attempt.number) + '</p>'
    return page(f'联测 #{attempt.number}', content, status)


def show_attempt(db, fields):
    view = service(db).view(number(fields, 'attempt'))
    return render_attempt(view)


def show_status_json(db, fields):
    return service(db).status_json(number(fields, 'attempt'))


def open_attempt(db, fields):
    sample_number = number(fields, 'sample')
    lead, side_text, route = (required(fields, key) for key in ('lead', 'side', 'route'))
    if side_text not in ('0', '1'):
        raise HoldInput('端位须为 0 或 1')
    view = service(db).open(sample_number, lead, int(side_text), route)
    opened = service(db).view(view.number)
    return render_attempt(opened, message='联测已开放，台端动作从下方办理页提交。', status=201)


def submit_station(db, fields):
    attempt_number = number(fields, 'attempt')
    operation = required(fields, 'operation')
    action = required(fields, 'action')
    subject = required(fields, 'subject')
    try:
        view = service(db).station_action(attempt_number, operation, action, subject)
    except StationUnavailable as error:
        view = service(db).view(attempt_number)
        return render_attempt(view, message=f'台端未受理：{error}', status=503)
    return render_attempt(view, message='台端动作已受理并持久记录。', status=201)


def submit_cancel(db, fields):
    attempt = service(db).cancel(number(fields, 'attempt'))
    view = service(db).view(attempt.number)
    return render_attempt(view, message='联测已取消；同一原样另开须使用新联测号。', status=201)


def submit_issue(db, fields):
    holder = service(db)
    attempt_number = number(fields, 'attempt')
    try:
        receipt_number, payload = holder.issue(attempt_number)
    except HoldConflict as error:
        view = holder.view(attempt_number)
        return render_attempt(view, message=f'拒签：{error}', status=409)
    return render_receipt_html(payload, status=201)


def render_receipt_html(payload, *, status=200):
    steps = ' → '.join(f'{step["from"]} 沿 {step["lead"]} 到 {step["to"]}'
                       for step in payload['evidence']['route_trace'])
    clamp_events = ''.join(f'<li>实记 #{item["seq"]}，任次 {item["cycle"]}，{text(item["action"])}</li>'
                           for item in payload['clamp']['events']) or '<li>无</li>'
    walk_events = ''.join(f'<li>实记 #{item["seq"]}，任次 {item["cycle"]}，{text(item["action"])}</li>'
                          for item in payload['walk']['events']) or '<li>无</li>'
    content = (f'<article id="hold-receipt" data-number="{payload["number"]}">'
               f'<h2>扶边夹持联测签页 #{payload["number"]}</h2>'
               f'<p>联测号 {payload["attempt"]}，普通试样 #{payload["sample"]}，'
               f'展图 {text(payload["drawing"])} 固定版 {payload["revision"]}</p>'
               f'<p>线端 {text(payload["lead"])}[{payload["side"]}]，路线 {text(payload["route"])}，'
               f'整程：{text(steps)}</p>'
               f'<p>实夹任次 {payload["clamp"]["cycle"]}，实走任次 {payload["walk"]["cycle"]}</p>'
               f'<h3>夹台实记</h3><ul>{clamp_events}</ul>'
               f'<h3>校样桌实记</h3><ul>{walk_events}</ul>'
               f'<h3>整程依据</h3><p>{text(payload["evidence"]["rule"])}</p></article>')
    content += '<p>' + link('同件 JSON', '/hold-proof/receipt.json', number=payload['number']) + '</p>'
    return page(f'联测签页 #{payload["number"]}', content, status)


def show_receipt_html(db, fields):
    payload = service(db).receipt(number(fields, 'number'))
    return render_receipt_html(payload)


def show_receipt_json(db, fields):
    return service(db).receipt(number(fields, 'number'))


def open_form(db, fields):
    sample_numbers = SampleArchive(db).numbers_for_drawing(
        required(fields, 'drawing')) if fields.get('drawing') else ()
    sample_field = input_field('sample', '普通试样号', fields.get('sample', ''))
    content = form('/hold-proof/open', sample_field
                   + input_field('lead', '引线号', fields.get('lead', ''))
                   + input_field('side', '端位 0 或 1', fields.get('side', ''))
                   + input_field('route', '具名路线号', fields.get('route', ''))
                   + '<button>开放联测</button>')
    if sample_numbers:
        content += '<p>可选原样：' + ' '.join(
            link(f'#{item}', '/sample', number=item) for item in sample_numbers) + '</p>'
    attempts = HoldProofStore(db).list_attempts()
    if attempts:
        content += '<h2>联测记录</h2><ul>' + ''.join(
            f'<li>{link(f"联测 #{item.number}", "/hold-proof", attempt=item.number)} '
            f'试样 #{item.sample} · {STATUS_CAPTION.get(item.status, item.status)}</li>'
            for item in attempts) + '</ul>'
    return page('扶边夹持联测', content)
