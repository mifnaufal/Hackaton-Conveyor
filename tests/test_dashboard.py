import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DashboardTests(unittest.TestCase):
    def test_export_embeds_actual_fixed_and_bug_traces(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'build') as folder:
            files = [Path(folder) / name for name in ('fixed.json', 'bug.json', 'view.html')]
            for variant, path in zip(('fixed', 'bug'), files):
                result = subprocess.run([sys.executable, ROOT / 'lab.py', '--variant', variant, '--json'],
                                        text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, int(variant == 'bug'), result.stderr)
                path.write_text(result.stdout, encoding='utf-8')
            result = subprocess.run([sys.executable, ROOT / 'make_demo.py', *files],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = re.search(r'<script id="reports" type="application/json">(.*?)</script>',
                                files[2].read_text(encoding='utf-8'), re.DOTALL)
            self.assertIsNotNone(payload)
            self.assertEqual(json.loads(payload.group(1)),
                             [json.loads(f.read_text(encoding='utf-8')) for f in files[:2]])
