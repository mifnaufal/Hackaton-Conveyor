import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ('fixed', 'restart-bug', 'sort-bug')


class ReplayExportTests(unittest.TestCase):
    def export(self, folder, variants=VARIANTS):
        files = []
        for variant in variants:
            result = subprocess.run([sys.executable, ROOT / 'lab.py', '--variant', variant, '--json'],
                                    text=True, capture_output=True, timeout=20)
            self.assertIn(result.returncode, (0, 1), result.stderr)
            path = Path(folder) / f'{variant}.json'
            path.write_text(result.stdout, encoding='utf-8')
            files.append(path)
        out = Path(folder) / 'replay.html'
        result = subprocess.run([sys.executable, ROOT / 'make_demo.py', *files, out],
                                capture_output=True, text=True, timeout=20)
        return result, files, out

    def test_export_embeds_all_three_reports_and_the_machine_drawing(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'build') as folder:
            result, files, out = self.export(folder)
            self.assertEqual(result.returncode, 0, result.stderr)
            html = out.read_text(encoding='utf-8')
            payload = re.search(r'<script id="reports" type="application/json">(.*?)</script>', html, re.DOTALL)
            self.assertIsNotNone(payload)
            data = json.loads(payload.group(1))
            self.assertEqual(data['reports'], [json.loads(f.read_text(encoding='utf-8')) for f in files])
            self.assertEqual([s['name'] for s in data['meta']['scenarios']],
                             ['sort', 'jam', 'lane-full', 'stuck-start', 'stop'])
            self.assertIn('function createSorterView', html)
            self.assertNotIn('src="/sorter_view.js"', html)
            self.assertNotIn('/* SORTER_VIEW */', html)

    def test_export_refuses_reports_in_the_wrong_order(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'build') as folder:
            result, _, out = self.export(folder, ('sort-bug', 'restart-bug', 'fixed'))
            self.assertEqual(result.returncode, 2)
            self.assertIn('fixed, restart-bug, sort-bug', result.stderr)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
