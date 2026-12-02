import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
NAMES = ['sort', 'jam', 'lane-full', 'stuck-start', 'stop']


class LabTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, ROOT / 'lab.py', *args], cwd=ROOT,
                              text=True, capture_output=True, timeout=20)

    def verdicts(self, report):
        return {s['name']: s['verdict'] for s in report['scenarios']}

    def test_fixed_passes_every_scenario_repeatably(self):
        result = self.cli('--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report['platform'], report['protocol']), ('host', 'CONVEYOR/2'))
        self.assertEqual(self.verdicts(report), dict.fromkeys(NAMES, 'PASS'))
        sort, jam, lane_full = report['scenarios'][:3]
        self.assertEqual({lane: [b[1] for b in boxes] for lane, boxes in sort['trace'][-1]['lanes'].items()},
                         {'A': ['A', 'A', 'A', 'A'], 'B': ['B', 'B', 'B', 'B']})
        self.assertEqual((jam['trace'][-1]['motor'], jam['trace'][-1]['state']), ('STOP', 'JAMMED'))
        self.assertIn('HOLDING', [row['state'] for row in lane_full['trace']])
        self.assertEqual(self.cli('--json').stdout, result.stdout)

    def test_restart_bug_is_caught_only_by_the_stuck_start_scenario(self):
        result = self.cli('--variant', 'restart-bug', '--json')
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(self.verdicts(report), dict.fromkeys(NAMES, 'PASS') | {'stuck-start': 'FAIL'})
        failure = report['scenarios'][3]['first_failure']
        self.assertEqual((failure['tick'], failure['rule'], failure['actual']), (10, 'unexpected-start', 'RUN'))

    def test_sort_bug_is_caught_by_a_box_in_the_wrong_lane(self):
        result = self.cli('--variant', 'sort-bug', '--json')
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(self.verdicts(report)['sort'], 'FAIL')
        self.assertEqual(self.verdicts(report)['jam'], 'PASS')
        failure = report['scenarios'][0]['first_failure']
        self.assertEqual((failure['tick'], failure['rule'], failure['actual']), (7, 'wrong-lane', 'lane B'))

    def test_disconnected_controller_is_invalid_not_pass(self):
        result = self.cli('--json', '--command', sys.executable, '-c',
                          "print('CONVEYOR/2 host fixed', flush=True)")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')

    def test_old_protocol_controller_is_invalid(self):
        result = self.cli('--json', '--command', sys.executable, '-c',
                          "print('CONVEYOR/1 host fixed', flush=True)")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('CONVEYOR/2', json.loads(result.stdout)['scenarios'][0]['error'])

    def test_host_binary_is_not_evidence_for_qnx(self):
        result = self.cli('--expect-platform', 'qnx', '--json')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')

    def test_unterminated_extra_data_makes_run_invalid(self):
        fake = ("import sys; print('CONVEYOR/2 host fixed', flush=True); "
                "exec(\"for line in sys.stdin:\\n print(line.split()[0] + ' STOP B STOPPED .....', flush=True)\"); "
                "sys.stdout.write('extra')")
        result = self.cli('--json', '--command', sys.executable, '-c', fake)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')

    def test_malformed_decision_is_invalid(self):
        fake = ("import sys; print('CONVEYOR/2 host fixed', flush=True); "
                "exec(\"for line in sys.stdin:\\n print(line.split()[0] + ' RUN C RUNNING .....', flush=True)\")")
        result = self.cli('--json', '--command', sys.executable, '-c', fake)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('Unexpected controller frame', json.loads(result.stdout)['scenarios'][0]['error'])

    def test_missing_binary_is_invalid_not_pass(self):
        result = self.cli('--json', '--command', 'no-conveyor-controller-available')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')
