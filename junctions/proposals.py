from dataclasses import dataclass
from itertools import product

from inspection.findings import Finding, conflict_findings
from inspection.observations import applicable_observations
from inspection.relations import check_relations
from junctions.history import Assignment
from junctions.restoration import prepare_restoration


@dataclass(frozen=True)
class ProofOptions:
    revision: int
    options: tuple[Assignment, ...]
    findings: tuple[Finding, ...]
    observations: tuple[int, ...]


def legal_assignments(prepared, observations):
    nodes = tuple(node.id for node in prepared.change.originals)
    fixed = dict(prepared.fixed)
    pending = set(prepared.pending)
    fixed_facts = tuple(fact for fact in observations if fact.left not in pending and fact.right not in pending)
    if check_relations(fixed_facts, fixed):
        return
    varying_facts = tuple(fact for fact in observations if fact not in fixed_facts)
    for points in product(nodes, repeat=len(prepared.pending)):
        assignment = tuple(zip(prepared.pending, points))
        if not check_relations(varying_facts, fixed | dict(assignment)):
            yield assignment


def conflict_evidence(prepared, observations):
    # Remove evidence that is unnecessary to demonstrate one contradiction.
    core = list(observations)
    for fact in reversed(observations):
        reduced = tuple(other for other in core if other.number != fact.number)
        if next(legal_assignments(prepared, reduced), None) is None:
            core = list(reduced)
    return tuple(core)


def build_proof(current, change, observations):
    prepared = prepare_restoration(current, change)
    facts = applicable_observations(current, observations)
    options = tuple(legal_assignments(prepared, facts))
    findings = () if options else conflict_findings(conflict_evidence(prepared, facts))
    return ProofOptions(current.number, options, findings, tuple(fact.number for fact in facts))
