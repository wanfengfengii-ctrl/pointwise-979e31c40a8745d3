from dataclasses import dataclass


@dataclass(frozen=True)
class EligibilityResult:
    allowed: bool
    message: str


def check_eligibility(revision, confirmation):
    if not revision.nodes:
        return EligibilityResult(False, '空图不能出样')
    if confirmation is None:
        return EligibilityResult(False, '该图版未完成校样')
    if (confirmation.drawing, confirmation.revision) != (revision.drawing, revision.number):
        return EligibilityResult(False, '核准记录不属于待签图版')
    connections = dict(endpoint for lead in revision.leads for endpoint in lead.ends())
    if any(connections.get(endpoint) != node for endpoint, node in confirmation.choice):
        return EligibilityResult(False, '核准接法与待签图版不相符')
    return EligibilityResult(True, '可出样')
