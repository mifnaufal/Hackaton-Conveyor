"""Bundle the three recorded lab reports into one offline replay page (no server needed)."""
import argparse
import json
from pathlib import Path

from lab import PROTOCOL, VARIANTS
from live import page_meta

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for variant in VARIANTS:
        parser.add_argument(variant.replace('-', '_'), type=Path, help=f'lab.py --json report for {variant}')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    paths = [getattr(args, v.replace('-', '_')) for v in VARIANTS]
    try:
        reports = [json.loads(p.read_text(encoding='utf-8-sig')) for p in paths]
        if not all(isinstance(r, dict) and r.get('variant') == v and r.get('protocol') == PROTOCOL
                   and r.get('platform') in ('host', 'qnx') and r.get('scenarios')
                   for r, v in zip(reports, VARIANTS)):
            raise ValueError(f'Expected {PROTOCOL} JSON reports from lab.py for {", ".join(VARIANTS)}, in that order')
        if len({r['platform'] for r in reports}) != 1:
            raise ValueError('All reports must come from the same target platform')
        template = (HERE / 'replay.html').read_text(encoding='utf-8')
        view = (HERE / 'sorter_view.js').read_text(encoding='utf-8')
        data = json.dumps(dict(meta=page_meta(), reports=reports), ensure_ascii=True).replace('<', r'<')
        page = template.replace('/* SORTER_VIEW */', view.replace('</', r'<\/'), 1).replace('/* LAB_REPORTS */', data, 1)
        args.output.write_text(page, encoding='utf-8')
    except (OSError, ValueError) as exc:
        parser.exit(2, f'Export failed: {exc}\n')


if __name__ == '__main__':
    main()
