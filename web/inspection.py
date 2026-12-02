import json

from drawing.store import DrawingStore
from inspection.findings import inspect_drawing, observation_label
from inspection.observations import ObservationStore, applicable_observations
from inspection.routes import route_ends
from web.views import form, hidden, input_field, link, number, page, required, select_field, text


def selected_revision(db, fields):
    drawing = required(fields, 'drawing')
    revision = number(fields, 'revision', optional=True)
    drawings = DrawingStore(db)
    return drawings.current(drawing) if revision is None else drawings.get_revision(drawing, revision)


def trace_content(trace):
    reachable = '、'.join(text(item) for item in trace.reachable)
    steps = ''.join(f'<li>{text(step.lead)}: {text(step.start)} → {text(step.end)}</li>' for step in trace.steps)
    return (f'<section><h2>{text(trace.route.id)} · {text(trace.route.name)}</h2>'
            f'<p>可达接点 {reachable}</p><ol>{steps}</ol></section>')


def observation_fields(revision, identity, route_id, at):
    route = revision.route_map().get(route_id)
    if route is None:
        raise ValueError(f'未知路线 {route_id}')
    ends = route_ends(revision, route, at)
    if len(ends) < 2:
        return '<p>该路线在所选接处少于两个可核线端。</p>'
    options = [(json.dumps([end.lead, end.side], ensure_ascii=False), f'{end.lead}[{end.side}]') for end in ends]
    controls = identity + hidden('route', route_id) + hidden('at', at)
    controls += select_field('left', '第一个线端', options) + select_field('right', '第二个线端', options)
    controls += select_field('relation', '核校关系', [('same', '同接'), ('different', '分接')])
    controls += input_field('source', '核校出处')
    return form('/observe', controls + '<button>记录核校</button>')


def show_inspection(db, fields, status=200, recorded=None):
    revision = selected_revision(db, fields)
    observations = ObservationStore(db).list_for_drawing(revision.drawing)
    report = inspect_drawing(revision, observations)
    content = link('打开所阅图版', '/drawing', drawing=revision.drawing, revision=revision.number)
    if recorded:
        content += f'<p>已记录依据 #{recorded.number}</p>'
    content += ''.join(trace_content(trace) for trace in report.traces) or '<p>本版无具名路线。</p>'
    findings = ''.join(f'<li>{text(item.text)}</li>' for item in report.findings)
    if findings:
        content += f'<h2>路线与接法问题</h2><ul>{findings}</ul>'
    current_facts = {fact.number for fact in applicable_observations(revision, observations)}
    if observations:
        content += '<h2>核校依据</h2><ul>'
        for fact in observations:
            state = '适用' if fact.number in current_facts else '历史依据'
            content += f'<li>{text(observation_label(fact))}（{state}）</li>'
        content += '</ul>'
    identity = hidden('drawing', revision.drawing) + hidden('revision', revision.number)
    if revision.routes:
        controls = identity + select_field('route', '具名路线', [(route.id, route.name) for route in revision.routes])
        controls += select_field('at', '所核接处', [(node.id, f'{node.id} · {node.name}') for node in revision.nodes])
        content += form('/inspect', controls + '<button>查看线端</button>', method='get')
        if 'route' in fields or 'at' in fields:
            content += observation_fields(revision, identity, required(fields, 'route'), required(fields, 'at'))
    return page('路线核校', content, status)


def submitted_end(revision, value):
    record = json.loads(value)
    if not isinstance(record, list) or len(record) != 2 or not isinstance(record[0], str):
        raise ValueError('须以引线号和端位选择线端')
    lead = revision.lead_map().get(record[0])
    if lead is None:
        raise ValueError(f'未知引线 {record[0]}')
    return lead.ref(record[1])


def submit_observation(db, fields):
    number(fields, 'revision')
    revision = selected_revision(db, fields)
    fact = ObservationStore(db).record(
        revision, required(fields, 'route'), required(fields, 'at'),
        submitted_end(revision, required(fields, 'left')), submitted_end(revision, required(fields, 'right')),
        required(fields, 'relation'), required(fields, 'source'),
    )
    return show_inspection(db, fields, status=201, recorded=fact)
