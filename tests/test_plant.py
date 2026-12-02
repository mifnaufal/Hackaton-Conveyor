"""The plant model and rule monitor, checked with tiny scripted stand-in controllers (no binary)."""
import unittest

from plant import DIVERTER, JAM_CELL, LANE_CAPACITY, SCENARIOS, Bench, Plant, run_script


def always(motor, divert='B'):
    state = 'RUNNING' if motor == 'RUN' else 'STOPPED'
    return lambda tick, frame: (motor, divert, state, '.....')


class PlantTests(unittest.TestCase):
    def test_boxes_advance_one_cell_per_run_and_leave_at_the_diverter(self):
        plant = Plant()
        plant.feed('A')
        for _ in range(DIVERTER):
            self.assertIsNone(plant.run('A'))
        self.assertEqual(plant.sensors()['pe_div'], 1)
        box, lane = plant.run('A')
        self.assertEqual((box['label'], lane), ('A', 'A'))
        self.assertEqual(len(plant.lanes['A']), 1)

    def test_scanner_reports_label_and_lane_full(self):
        plant = Plant({'B': ['B'] * LANE_CAPACITY})
        plant.feed('B')
        plant.run('B')
        plant.run('B')
        self.assertEqual(plant.sensors(), dict(scan=1, label=1, pe_div=0, full_a=0, full_b=1))

    def test_obstruction_holds_a_box_and_the_ones_behind_queue_up(self):
        plant = Plant()
        plant.blocked = True
        plant.feed('A')
        for _ in range(JAM_CELL):
            plant.run('B')
        plant.feed('B')
        for _ in range(6):
            plant.run('B')
        self.assertEqual([b and b['label'] for b in plant.belt], [None, None, None, 'B', 'A', None, None])
        self.assertEqual([b['label'] for b in plant.clear_jam()], ['B', 'A'])


class MonitorTests(unittest.TestCase):
    def test_a_controller_that_ignores_stop_fails_the_stop_scenario(self):
        trace, failure = run_script(Bench(always('RUN')), SCENARIOS['stop'])
        self.assertEqual((failure['rule'], failure['tick']), ('stop', 4))

    def test_a_controller_that_never_stops_for_a_jam_fails_within_three_slipping_ticks(self):
        _, failure = run_script(Bench(always('RUN')), SCENARIOS['jam'])
        self.assertEqual(failure['rule'], 'jam-not-stopped')

    def test_a_controller_that_always_diverts_to_a_fails_sorting_and_overflows_a_full_lane(self):
        _, failure = run_script(Bench(always('RUN', 'A')), SCENARIOS['sort'])
        self.assertEqual(failure['rule'], 'wrong-lane')
        bench = Bench(always('RUN', 'A'), SCENARIOS['lane-full']['prefill'])
        run_script(bench, SCENARIOS['lane-full'])
        self.assertIn('overflow', [f['rule'] for f in bench.failures])

    def test_a_controller_that_never_runs_fails_the_goal_not_a_rule(self):
        _, failure = run_script(Bench(always('STOP')), SCENARIOS['sort'])
        self.assertEqual((failure['rule'], failure['actual']), ('goal', '0 sorted'))

    def test_held_start_during_reset_does_not_count_as_a_new_start(self):
        frames = []

        def controller(tick, frame):
            frames.append(frame)
            if tick <= 2:
                return 'STOP', 'B', 'JAMMED', '.....'
            return 'RUN', 'B', 'RUNNING', '.....'   # restarts on the reset tick
        bench = Bench(controller)
        bench.act('hold')
        bench.step()
        bench.step()
        bench.act('reset')
        bench.step()
        self.assertEqual((frames[-1]['start'], frames[-1]['reset']), (1, 1))
        self.assertEqual(bench.failures[0]['rule'], 'unexpected-start')

    def test_reset_outside_a_jam_is_ignored_by_the_monitor(self):
        bench = Bench(always('RUN'))
        bench.act('start')
        bench.step()
        bench.act('reset')
        bench.step()
        bench.step()
        self.assertEqual(bench.failures, [])
