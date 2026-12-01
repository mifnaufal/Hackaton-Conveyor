import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LabTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, ROOT / 'lab.py', *args], cwd=ROOT,
                              text=True, capture_output=True, timeout=12)

    def test_fixed_completes_all_scenarios_repeatably(self):
        result = self.cli('--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['platform'], 'host')
        self.assertEqual([(s['name'], s['verdict']) for s in report['scenarios']],
                         [('normal', 'PASS'), ('jam', 'PASS'), ('recovery', 'PASS')])
        normal, jam, recovery = (s['trace'] for s in report['scenarios'])
        self.assertEqual(normal[4]['outlet'], 1)
        self.assertTrue(normal[4]['delivered'])
        self.assertEqual((jam[6]['motor'], jam[6]['state'], jam[6]['position']), ('STOP', 'JAMMED', 2))
        self.assertEqual([row['position'] for row in recovery[9:13]], [1, 1, 1, 2])
        self.assertEqual(self.cli('--json').stdout, result.stdout)

    def test_bug_is_caught_by_actual_package_motion(self):
        result = self.cli('--variant', 'bug', '--json')
        self.assertEqual(result.returncode, 1, result.stderr)
        normal, jam, recovery = json.loads(result.stdout)['scenarios']
        self.assertEqual([normal['verdict'], jam['verdict'], recovery['verdict']], ['PASS', 'PASS', 'FAIL'])
        self.assertEqual(recovery['first_failure']['tick'], 10)
        self.assertEqual(recovery['first_failure']['actual'], 2)
        self.assertEqual(recovery['first_failure']['expected'], 1)

    def test_disconnected_controller_is_invalid_not_pass(self):
        result = self.cli('--json', '--command', sys.executable, '-c',
                          "print('CONVEYOR/1 host fixed', flush=True)")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')

    def test_host_binary_is_not_evidence_for_qnx(self):
        result = self.cli('--expect-platform', 'qnx', '--json')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')

    def test_unterminated_extra_data_makes_run_invalid(self):
        fake = ("import sys; print('CONVEYOR/1 host fixed', flush=True); "
                "exec(\"for line in sys.stdin:\\n print(line.split()[0] + ' RUN RUNNING', flush=True)\"); "
                "sys.stdout.write('extra')")
        result = self.cli('--json', '--command', sys.executable, '-c', fake)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')

    def test_missing_binary_is_invalid_not_pass(self):
        result = self.cli('--json', '--command', 'no-conveyor-controller-available')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scenarios'][0]['verdict'], 'INVALID')
