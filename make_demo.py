"""Bundle two recorded lab reports into an offline browser replay."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixed', type=Path)
    parser.add_argument('bug', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        reports = [json.loads(p.read_text(encoding='utf-8-sig')) for p in (args.fixed, args.bug)]
        if not all(isinstance(r, dict) and r.get('variant') == v and r.get('platform') in ('host', 'qnx')
                   and r.get('scenarios') for r, v in zip(reports, ('fixed', 'bug'))):
            raise ValueError('Expected fixed and bug JSON reports from lab.py, in that order')
        if reports[0]['platform'] != reports[1]['platform']:
            raise ValueError('Both reports must be from the same target platform')
        template = Path(__file__).with_name('replay.html').read_text(encoding='utf-8')
        data = json.dumps(reports, ensure_ascii=True).replace('<', r'\u003c')
        args.output.write_text(template.replace('/* LAB_REPORTS */', data, 1), encoding='utf-8')
    except (OSError, ValueError) as exc:
        parser.exit(2, f'Export failed: {exc}\n')


if __name__ == '__main__':
    main()
