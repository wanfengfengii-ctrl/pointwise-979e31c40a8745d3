from dataclasses import dataclass

from inspection.observations import Observation


@dataclass(frozen=True)
class RelationResult:
    observation: Observation
    left_node: str
    right_node: str
    satisfied: bool


def evaluate_relation(observation, connections):
    left = connections[observation.left]
    right = connections[observation.right]
    satisfied = (left == right) == (observation.relation == 'same')
    return RelationResult(observation, left, right, satisfied)


def check_relations(observations, connections):
    failures = []
    for observation in observations:
        result = evaluate_relation(observation, connections)
        if not result.satisfied:
            failures.append(result)
    return tuple(failures)
