import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXED = ROOT / 'build' / ('controller.exe' if os.name == 'nt' else 'controller')


class ControllerTests(unittest.TestCase):
    def run_controller(self, lines):
        self.assertTrue(FIXED.is_file(), 'Build the controller first')
        result = subprocess.run([FIXED], input='\n'.join(lines) + '\n',
                                text=True, capture_output=True, timeout=5)
        return result.returncode, result.stdout.splitlines()[1:]

    def test_initially_stopped_then_starts_only_on_command(self):
        self.assertEqual(self.run_controller(['1 0 0 0 0', '2 1 0 1 0', '3 0 1 0 0']),
                         (0, ['1 STOP STOPPED', '2 RUN RUNNING', '3 RUN RUNNING']))

    def test_stops_when_seen_package_never_reaches_exit(self):
        code, rows = self.run_controller(['1 1 0 1 0'] + [f'{n} 0 0 0 0' for n in range(2, 9)])
        self.assertEqual(code, 0)
        self.assertEqual(rows[5:], ['6 RUN RUNNING', '7 STOP JAMMED', '8 STOP JAMMED'])

    def test_reset_never_reuses_a_held_start(self):
        code, rows = self.run_controller(['1 1 0 1 0'] + [f'{n} 0 0 1 0' for n in range(2, 8)] +
                                         ['8 1 0 1 1', '9 0 0 1 0', '10 0 0 1 1',
                                          '11 0 0 1 0', '12 0 0 0 0', '13 0 0 1 0'])
        self.assertEqual(code, 0)
        self.assertEqual(rows[7:], ['8 STOP JAMMED', '9 STOP JAMMED', '10 STOP READY',
                                    '11 STOP READY', '12 STOP READY', '13 RUN RUNNING'])

    def test_rejects_missing_tick_or_invalid_sensor_value(self):
        for line in ['2 0 0 0 0', '1 2 0 0 0', '1 0 0 0 0 extra']:
            with self.subTest(line=line):
                code, rows = self.run_controller([line])
                self.assertNotEqual(code, 0)
                self.assertEqual(rows, [])
