import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXE = '.exe' if os.name == 'nt' else ''
FIXED = ROOT / 'build' / f'controller{EXE}'
SORT_BUG = ROOT / 'build' / f'controller-sort-bug{EXE}'

# frame fields after the tick: scan label pe_div full_a full_b start stop reset


class ControllerTests(unittest.TestCase):
    def run_controller(self, lines, binary=FIXED):
        self.assertTrue(binary.is_file(), 'Build the controller first: python build.py')
        result = subprocess.run([binary], input=''.join(line + '\n' for line in lines),
                                text=True, capture_output=True, timeout=5)
        return result.returncode, result.stdout.splitlines()

    def test_banner_names_protocol_platform_and_variant(self):
        code, rows = self.run_controller([])
        self.assertEqual((code, rows), (0, ['CONVEYOR/2 host fixed']))

    def test_stopped_until_start_then_tracks_scanned_box_to_diverter(self):
        code, rows = self.run_controller([
            '1 0 0 0 0 0 0 0 0',   # idle
            '2 0 0 0 0 0 1 0 0',   # START
            '3 1 0 0 0 0 0 0 0',   # an A box reaches the scanner
            '4 0 0 0 0 0 0 0 0', '5 0 0 0 0 0 0 0 0', '6 0 0 0 0 0 0 0 0',
            '7 0 0 1 0 0 0 0 0',   # it reaches the diverter photo-eye
        ])
        self.assertEqual(code, 0)
        self.assertEqual(rows[1:], ['1 STOP B STOPPED .....', '2 RUN B RUNNING .....', '3 RUN B RUNNING A....',
                                    '4 RUN B RUNNING .A...', '5 RUN B RUNNING ..A..', '6 RUN B RUNNING ...A.',
                                    '7 RUN A RUNNING ....A'])

    def test_b_box_goes_straight_and_full_lane_holds(self):
        lines = ['1 0 0 0 0 0 1 0 0', '2 1 1 0 0 0 0 0 0'] + [f'{n} 0 0 0 0 0 0 0 0' for n in range(3, 6)]
        code, rows = self.run_controller(lines + ['6 0 0 1 0 1 0 0 0', '7 0 0 1 0 0 0 0 0'])
        self.assertEqual(code, 0)
        self.assertEqual(rows[-2:], ['6 STOP B HOLDING ....B', '7 RUN B RUNNING ....B'])

    def test_missing_box_at_diverter_is_a_jam_and_reset_needs_a_new_start(self):
        lines = ['1 0 0 0 0 0 1 0 0', '2 1 0 0 0 0 1 0 0'] + [f'{n} 0 0 0 0 0 1 0 0' for n in range(3, 7)]
        lines += ['7 0 0 0 0 0 1 0 1', '8 0 0 0 0 0 1 0 0', '9 0 0 0 0 0 0 0 0', '10 0 0 0 0 0 1 0 0']
        code, rows = self.run_controller(lines)
        self.assertEqual(code, 0)
        self.assertEqual([r.split()[3] for r in rows[1:]],
                         ['RUNNING', 'RUNNING', 'RUNNING', 'RUNNING', 'RUNNING', 'JAMMED',
                          'READY', 'READY', 'READY', 'RUNNING'])

    def test_stop_wins_immediately(self):
        code, rows = self.run_controller(['1 0 0 0 0 0 1 0 0', '2 0 0 0 0 0 0 1 0', '3 0 0 0 0 0 0 0 0'])
        self.assertEqual(rows[1:], ['1 RUN B RUNNING .....', '2 STOP B STOPPED .....', '3 STOP B STOPPED .....'])

    def test_sort_bug_decides_with_the_box_behind(self):
        lines = ['1 0 0 0 0 0 1 0 0', '2 1 0 0 0 0 0 0 0', '3 1 1 0 0 0 0 0 0'] + \
                [f'{n} 0 0 0 0 0 0 0 0' for n in range(4, 6)] + ['6 0 0 1 0 0 0 0 0']
        _, fixed = self.run_controller(lines)
        _, bug = self.run_controller(lines, SORT_BUG)
        self.assertEqual(fixed[-1], '6 RUN A RUNNING ...BA')
        self.assertEqual(bug[-1], '6 RUN B RUNNING ...BA')

    def test_rejects_missing_tick_or_invalid_sensor_value(self):
        for line in ['2 0 0 0 0 0 0 0 0', '1 2 0 0 0 0 0 0 0', '1 0 0 0 0 0 0 0 0 extra', '1 0 0 0 0 0 0 0']:
            with self.subTest(line=line):
                code, rows = self.run_controller([line])
                self.assertNotEqual(code, 0)
                self.assertEqual(rows[1:], [])
