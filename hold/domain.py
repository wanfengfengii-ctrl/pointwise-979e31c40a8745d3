"""纯领域判定：两台各自的实记号没有共同台钟，顺序只在本台有意义。

馆台不使用任何墙钟时间，只凭两台已经受理并持久记录的实记，以及馆台在
每次业务动作时观测到的任次（因果链），判定同一次实夹是否覆盖整趟实走。
"""
from dataclasses import dataclass

from drawing.leads import LeadEnd
from inspection.routes import RouteTrace, trace_route


WAITING = 'waiting'
INTERRUPTED = 'interrupted'
ELIGIBLE = 'eligible'
CANCELLED = 'cancelled'
ISSUED = 'issued'

TERMINAL_STATUSES = (CANCELLED, ISSUED)


@dataclass(frozen=True)
class HoldSubject:
    sample: int
    endpoint: LeadEnd

    def label(self):
        return f'{self.sample}:{self.endpoint.lead}[{self.endpoint.side}]'


@dataclass(frozen=True)
class WalkSubject:
    sample: int
    route: str

    def label(self):
        return f'{self.sample}:{self.route}'


def parse_subject(label):
    """解析台端现场标签，如 '1:c[0]' 或 '1:r-c'。"""
    if not isinstance(label, str) or ':' not in label:
        raise ValueError('现场标签须为 原样号:对象')
    sample_text, target = label.split(':', 1)
    if not sample_text.isdecimal() or int(sample_text) < 1:
        raise ValueError('现场标签的原样号无效')
    return int(sample_text), target


def parse_hold_subject(label):
    sample, target = parse_subject(label)
    if len(target) < 4 or target[-1] != ']' or '[' not in target:
        raise ValueError('夹持对象须为 引线号[端位]')
    lead, side_text = target[:-1].split('[', 1)
    if side_text not in ('0', '1') or not lead:
        raise ValueError('夹持端位须为 0 或 1')
    return HoldSubject(sample, LeadEnd(lead, int(side_text), 1))


def parse_walk_subject(label):
    sample, route = parse_subject(label)
    if not route:
        raise ValueError('走线对象须含具名路线号')
    return WalkSubject(sample, route)


def trace_named_route(revision, route_id):
    route = revision.route_map().get(route_id)
    if route is None:
        raise ValueError(f'未知路线 {route_id}')
    trace = trace_route(revision, route)
    if trace.gap is not None:
        raise ValueError(f'路线 {route_id} 在固定图版上走不通')
    return trace


def endpoint_on_route(trace: RouteTrace, endpoint: LeadEnd):
    return any(step.entry == endpoint or step.exit == endpoint for step in trace.steps)


def opening_cycle(event):
    return event['cycle'] if isinstance(event, dict) else event.cycle


def event_action(event):
    return event['action'] if isinstance(event, dict) else event.action


def event_seq(event):
    return event['seq'] if isinstance(event, dict) else event.seq


def event_subject(event):
    return event['subject'] if isinstance(event, dict) else event.subject


def events_for_subject(events, subject):
    return [event for event in events if event_subject(event) == subject]


def grip_at(events, subject, cycle):
    """找到指定任次开端的 grip 实记。"""
    for event in events_for_subject(events, subject):
        if event_action(event) == 'grip' and opening_cycle(event) == cycle:
            return event
    return None


def matching_release(events, subject, grip):
    """返回终结该次实夹（同一任次）的实解；该 grip 仍在办则返回 None。

    夹台本台实记号只在本台有序：一次 grip 之后的第一条同对象、同任次
    release 就是它的配对实解；中间若出现新的 grip，则旧实夹已被新实夹
    接续，旧任次的终结实解在它之前。
    """
    for event in events_for_subject(events, subject):
        if event_seq(event) <= event_seq(grip):
            continue
        if event_action(event) == 'release' and opening_cycle(event) == opening_cycle(grip):
            return event
        if event_action(event) == 'grip':
            break
    return None


def find_walk_cycle(events, subject):
    """校样桌上该对象的完整实走任次；未起步或未完成返回 None。"""
    scoped = events_for_subject(events, subject)
    starts = [event for event in scoped if event_action(event) == 'start']
    finishes = [event for event in scoped if event_action(event) == 'finish']
    if not starts or not finishes:
        return None
    start, finish = starts[-1], finishes[-1]
    if event_seq(finish) <= event_seq(start):
        return None
    return opening_cycle(start), event_seq(start), event_seq(finish)


@dataclass(frozen=True)
class HoldAssessment:
    status: str
    reason: str
    clamp_cycle: int | None = None
    walk_cycle: int | None = None
    clamp_event: dict | None = None
    walk_start: dict | None = None
    walk_finish: dict | None = None
    evidence: tuple[dict, ...] = ()


def assess(attempt, clamp_events, walk_events):
    """依据两台实况和馆台因果观测，给出联测资格。

    attempt 为含下列键的映射：status、clamp_subject、walk_subject、
    start_cycle（起步时馆台观测到的实夹任次，未起步为 None）、
    finish_cycle（完成时观测到的实夹任次，未完成为 None）。
    """
    if attempt['status'] in TERMINAL_STATUSES:
        return HoldAssessment(attempt['status'], '该联测已结束' if attempt['status'] == ISSUED else '该联测已取消')

    clamp_subject, walk_subject = attempt['clamp_subject'], attempt['walk_subject']
    start_cycle, finish_cycle = attempt.get('start_cycle'), attempt.get('finish_cycle')

    walk = find_walk_cycle(walk_events, walk_subject)
    if walk is None:
        return HoldAssessment(WAITING, '校样桌尚未记录完整实走')
    walk_cycle, start_seq, finish_seq = walk
    walk_start = next(event for event in walk_events
                      if event_subject(event) == walk_subject and event_action(event) == 'start'
                      and opening_cycle(event) == walk_cycle)
    walk_finish = next(event for event in walk_events
                       if event_subject(event) == walk_subject and event_action(event) == 'finish'
                       and event_seq(event) == finish_seq)

    if start_cycle is None or finish_cycle is None:
        return HoldAssessment(WAITING, '馆台尚未核实本趟实走的起步与完成',
                              walk_cycle=walk_cycle, walk_start=walk_start, walk_finish=walk_finish)
    if start_cycle != finish_cycle:
        # 馆台在起步、完成两次办理之间观测到换夹，实走已被实解打断。
        return HoldAssessment(INTERRUPTED, '实走途中夹台实解后同位重夹，承托已中断',
                              clamp_cycle=start_cycle, walk_cycle=walk_cycle,
                              walk_start=walk_start, walk_finish=walk_finish, evidence=())

    grip = grip_at(clamp_events, clamp_subject, start_cycle)
    if grip is None:
        return HoldAssessment(WAITING, '起步时的实夹任次尚待夹台核实',
                              walk_cycle=walk_cycle, walk_start=walk_start, walk_finish=walk_finish)

    evidence = (
        {'station': 'clamp', 'point': 'grip', 'seq': event_seq(grip), 'cycle': start_cycle,
         'subject': clamp_subject},
        {'station': 'walk', 'point': 'start', 'seq': event_seq(walk_start), 'cycle': walk_cycle,
         'subject': walk_subject},
        {'station': 'walk', 'point': 'finish', 'seq': event_seq(walk_finish), 'cycle': walk_cycle,
         'subject': walk_subject},
    )
    # 没有共同台钟：馆台在实走起步、完成两次办理时分别确认承托实夹任次。
    # 两次为同一 grip 任次后，再看该 grip 在夹台本台是否仍在办——若它已被
    # 自己的配对实解终结（即便之后同位重夹），同一次实夹就没有覆盖全程。
    release = matching_release(clamp_events, clamp_subject, grip)
    if release is not None:
        return HoldAssessment(INTERRUPTED, '承托实夹已被实解，同位重夹仍属中断，不能覆盖整趟实走',
                              clamp_cycle=start_cycle, walk_cycle=walk_cycle, clamp_event=grip,
                              walk_start=walk_start, walk_finish=walk_finish,
                              evidence=evidence + ({'station': 'clamp', 'point': 'release',
                                                    'seq': event_seq(release),
                                                    'cycle': opening_cycle(release),
                                                    'subject': clamp_subject},))
    return HoldAssessment(ELIGIBLE, '同一次实夹覆盖本趟实走的起步、完成及全程',
                          clamp_cycle=start_cycle, walk_cycle=walk_cycle, clamp_event=grip,
                          walk_start=walk_start, walk_finish=walk_finish, evidence=evidence)
