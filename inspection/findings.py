from dataclasses import dataclass

from inspection.observations import applicable_observations
from inspection.relations import check_relations
from inspection.routes import trace_route


@dataclass(frozen=True)
class Finding:
    code: str
    text: str
    leads: tuple[str, ...] = ()
    evidence: tuple[int, ...] = ()


@dataclass(frozen=True)
class DrawingInspection:
    traces: tuple
    findings: tuple[Finding, ...]


def observation_label(fact):
    relation = '同接' if fact.relation == 'same' else '分接'
    return (f'依据 #{fact.number}，{fact.route} / {fact.at}，'
            f'{fact.left.lead}[{fact.left.side}] 与 {fact.right.lead}[{fact.right.side}] {relation}，'
            f'版 {fact.revision}，出处 {fact.source}')


def inspect_drawing(revision, observations=()):
    traces = tuple(trace_route(revision, route) for route in revision.routes)
    findings = []
    for trace in traces:
        gap = trace.gap
        if gap:
            findings.append(Finding('route-gap', f'{trace.route.id} 第 {gap.position} 段，点 {gap.node}，'
                                    f'线 {gap.lead}，{gap.reason}', (gap.lead,)))
    current = applicable_observations(revision, observations)
    connections = dict(pair for lead in revision.leads for pair in lead.ends())
    for failure in check_relations(current, connections):
        fact = failure.observation
        findings.append(Finding('relation-open', observation_label(fact),
                                (fact.left.lead, fact.right.lead), (fact.number,)))
    return DrawingInspection(traces, tuple(findings))


def conflict_findings(observations):
    return tuple(Finding('proof-conflict', observation_label(fact),
                         (fact.left.lead, fact.right.lead), (fact.number,))
                 for fact in sorted(observations, key=lambda fact: fact.number))
