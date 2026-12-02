import unittest

from hold.domain import (ELIGIBLE, INTERRUPTED, WAITING, assess, find_walk_cycle,
                         parse_hold_subject, parse_walk_subject)


def grip(seq, subject, cycle):
    return {'seq': seq, 'operation': f'o{seq}', 'action': 'grip', 'subject': subject, 'cycle': cycle}


def release(seq, subject, cycle):
    return {'seq': seq, 'operation': f'o{seq}', 'action': 'release', 'subject': subject, 'cycle': cycle}


def start(seq, subject, cycle):
    return {'seq': seq, 'operation': f'o{seq}', 'action': 'start', 'subject': subject, 'cycle': cycle}


def finish(seq, subject, cycle):
    return {'seq': seq, 'operation': f'o{seq}', 'action': 'finish', 'subject': subject, 'cycle': cycle}


CLAMP = '1:c[0]'
WALK = '1:r-c'


def attempt(start_cycle=None, finish_cycle=None, status='waiting'):
    return {'status': status, 'clamp_subject': CLAMP, 'walk_subject': WALK,
            'start_cycle': start_cycle, 'finish_cycle': finish_cycle}


class DomainAssessmentTests(unittest.TestCase):
    def test_identical_local_histories_are_separated_by_hall_observation(self):
        # 两种现场时序在两台本地留下完全相同的实记，区别只在馆台观测到的任次。
        clamp_events = [grip(1, CLAMP, 1), release(2, CLAMP, 1), grip(3, CLAMP, 3)]
        walk_events = [start(1, WALK, 1), finish(2, WALK, 1)]

        # 起步前换夹：起步、完成都观测到新实夹任次 3，夹台任次 3 之后无实解。
        before = assess(attempt(start_cycle=3, finish_cycle=3), clamp_events, walk_events)
        self.assertEqual(before.status, ELIGIBLE)
        self.assertEqual(before.clamp_cycle, 3)
        self.assertEqual(before.walk_cycle, 1)

        # 走线中换夹：起步观测任次 1，完成观测任次 3。
        during = assess(attempt(start_cycle=1, finish_cycle=3), clamp_events, walk_events)
        self.assertEqual(during.status, INTERRUPTED)

    def test_release_recorded_after_grip_makes_cycle_broken(self):
        clamp_events = [grip(1, CLAMP, 1), release(2, CLAMP, 1)]
        walk_events = [start(1, WALK, 1), finish(2, WALK, 1)]
        result = assess(attempt(start_cycle=1, finish_cycle=1), clamp_events, walk_events)
        self.assertEqual(result.status, INTERRUPTED)
        self.assertIn('实解', result.reason)

    def test_missing_walk_is_waiting(self):
        self.assertEqual(assess(attempt(start_cycle=1, finish_cycle=1),
                                [grip(1, CLAMP, 1)], []).status, WAITING)
        self.assertEqual(assess(attempt(start_cycle=1, finish_cycle=1),
                                [grip(1, CLAMP, 1)], [start(1, WALK, 1)]).status, WAITING)

    def test_missing_hall_observation_is_waiting_even_when_station_complete(self):
        clamp_events = [grip(1, CLAMP, 1)]
        walk_events = [start(1, WALK, 1), finish(2, WALK, 1)]
        self.assertEqual(assess(attempt(), clamp_events, walk_events).status, WAITING)
        self.assertEqual(assess(attempt(start_cycle=1), clamp_events, walk_events).status, WAITING)

    def test_unknown_grip_cycle_is_waiting(self):
        walk_events = [start(1, WALK, 1), finish(2, WALK, 1)]
        result = assess(attempt(start_cycle=9, finish_cycle=9), [grip(1, CLAMP, 1)], walk_events)
        self.assertEqual(result.status, WAITING)

    def test_other_subjects_do_not_count(self):
        clamp_events = [grip(1, CLAMP, 1), release(2, '2:c[0]', 1), grip(3, CLAMP, 1)]
        walk_events = [start(1, WALK, 1), finish(2, WALK, 1)]
        result = assess(attempt(start_cycle=1, finish_cycle=1), clamp_events, walk_events)
        self.assertEqual(result.status, ELIGIBLE)

    def test_walk_cycle_detection(self):
        self.assertIsNone(find_walk_cycle([start(1, WALK, 1)], WALK))
        self.assertEqual(find_walk_cycle([start(1, WALK, 1), finish(2, WALK, 1)], WALK), (1, 1, 2))

    def test_subject_parsing(self):
        hold = parse_hold_subject('7:c[0]')
        self.assertEqual((hold.sample, hold.endpoint.lead, hold.endpoint.side), (7, 'c', 0))
        self.assertEqual(parse_walk_subject('7:r-c').route, 'r-c')
        with self.assertRaises(ValueError):
            parse_hold_subject('7:c[2]')
        with self.assertRaises(ValueError):
            parse_walk_subject('r-c')


if __name__ == '__main__':
    unittest.main()
