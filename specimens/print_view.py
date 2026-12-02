from html import escape


def render_print_view(sample):
    revision, confirmation = sample.revision, sample.confirmation
    points = ''.join(f'<li>{escape(node.id)} · {escape(node.name)}</li>' for node in revision.nodes)
    leads = ''.join(f'<li>{escape(lead.id)} · {escape(lead.name)} · '
                    f'{escape(lead.start)} → {escape(lead.end)}</li>' for lead in revision.leads)
    choices = ''.join(f'<li>{escape(endpoint.lead)}[{endpoint.side}] → {escape(node)}</li>'
                      for endpoint, node in confirmation.choice)
    evidence = '、'.join(str(number) for number in confirmation.observations) or '无'
    choice_list = f'<ul>{choices}</ul>' if choices else '<p>原引线归位。</p>'
    return (f'<article id="sample" data-number="{sample.number}"><h2>{escape(revision.title)}</h2>'
            f'<p>展图 {escape(revision.drawing)}，固定版 {revision.number}，{escape(revision.source)}</p>'
            f'<p>核准 #{confirmation.number}，暂并 #{confirmation.change}，原校样 #{confirmation.proof}'
            f'（版 {confirmation.proof_revision}），确认基础版 {confirmation.from_revision}，依据 {evidence}</p>'
            f'<p>签发出处 {escape(sample.source)}</p><h3>接点</h3><ul>{points}</ul>'
            f'<h3>引线</h3><ul>{leads}</ul><h3>核准接法</h3>{choice_list}</article>')
