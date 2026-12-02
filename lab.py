"""Run the A/B sorter test scenarios against a native controller over stdin/stdout."""
import argparse
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import re
import subprocess
import threading

from plant import DIVERTER, FRAME_FIELDS, SCANNER, SCENARIOS, STATES, Bench, run_script

ROOT = Path(__file__).resolve().parent
VARIANTS = ('fixed', 'restart-bug', 'sort-bug')
PROTOCOL = 'CONVEYOR/2'
TIMEOUT = 3
TRACK = re.compile(r'^[AB.]{%d}$' % (DIVERTER - SCANNER + 1))


class InvalidRun(Exception):
    pass


def read_lines(pipe, queue):
    try:
        while line := pipe.readline(81):
            if len(line) > 80 or not line.endswith(b'\n'):
                raise InvalidRun('Malformed or oversized controller line')
            queue.put_nowait(line)
    except (InvalidRun, OSError, ValueError, Full) as exc:
        try:
            queue.put_nowait(InvalidRun(str(exc) or 'Controller output queue overflow'))
        except Full:
            pass
    else:
        try:
            queue.put_nowait(None)
        except Full:
            pass


class Controller:
    def __init__(self, process):
        self.process = process
        self.lines = Queue(maxsize=16)
        threading.Thread(target=read_lines, args=(process.stdout, self.lines), daemon=True).start()

    def receive(self, allow_eof=False):
        try:
            row = self.lines.get(timeout=TIMEOUT)
        except Empty as exc:
            raise InvalidRun('Controller response timed out') from exc
        if isinstance(row, InvalidRun):
            raise row
        if row is None:
            if allow_eof:
                return None
            raise InvalidRun('Controller output ended before the scenario completed')
        try:
            return row.decode('ascii').rstrip('\r\n')
        except UnicodeDecodeError as exc:
            raise InvalidRun('Controller response is not ASCII') from exc

    def exchange(self, tick, frame):
        line = ' '.join(str(v) for v in (tick, *(frame[k] for k in FRAME_FIELDS)))
        self.process.stdin.write(f'{line}\n'.encode('ascii'))
        self.process.stdin.flush()
        fields = self.receive().split()
        if (len(fields) != 5 or fields[0] != str(tick) or fields[3] not in STATES or
                fields[1] != ('RUN' if fields[3] == 'RUNNING' else 'STOP') or fields[2] not in ('A', 'B') or
                not TRACK.match(fields[4])):
            raise InvalidRun(f'Unexpected controller frame at tick {tick}')
        return tuple(fields[1:])

    def finish(self):
        self.process.stdin.close()
        if self.receive(allow_eof=True) is not None:
            raise InvalidRun('Controller sent an unsolicited frame')
        if self.process.wait(timeout=TIMEOUT):
            raise InvalidRun('Controller exited with a nonzero status')


def start_controller(command, platform, variant):
    """Start a controller process and check its banner. Returns (process, controller)."""
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        controller = Controller(process)
        hello = controller.receive()
        if hello != f'{PROTOCOL} {platform} {variant}':
            raise InvalidRun(f'Expected {PROTOCOL} {platform}/{variant}, got {hello!r}')
    except BaseException:
        process.kill()
        process.wait()
        raise
    return process, controller


def run_scenario(command, name, platform, variant):
    trace = []
    try:
        process, controller = start_controller(command, platform, variant)
        with process:
            try:
                scenario = SCENARIOS[name]
                bench = Bench(controller.exchange, scenario['prefill'])
                trace, failure = run_script(bench, scenario, trace.append)
                controller.finish()
            finally:
                if process.poll() is None:
                    process.kill()
    except (OSError, InvalidRun, subprocess.TimeoutExpired) as exc:
        return dict(name=name, verdict='INVALID', trace=trace, error=str(exc))
    return dict(name=name, verdict='FAIL' if failure else 'PASS', trace=trace, first_failure=failure)


def run_lab(command, platform, variant):
    return dict(platform=platform, variant=variant, protocol=PROTOCOL,
                scenarios=[run_scenario(command, name, platform, variant) for name in SCENARIOS])


def host_command(variant):
    name = 'controller' if variant == 'fixed' else f'controller-{variant}'
    return [str(ROOT / 'build' / (name + ('.exe' if os.name == 'nt' else '')))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=VARIANTS, default='fixed')
    parser.add_argument('--expect-platform', choices=('host', 'qnx'), default='host')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--command', nargs=argparse.REMAINDER, help='Controller command; must be last')
    args = parser.parse_args()
    report = run_lab(args.command or host_command(args.variant), args.expect_platform, args.variant)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f'Target expected: {report["platform"]} | Variant: {report["variant"]}')
        for row in report['scenarios']:
            failure = row.get('first_failure')
            detail = row.get('error') or (f'tick {failure["tick"]}: {failure["message"]} '
                                          f'expected {failure["expected"]}, got {failure["actual"]}'
                                          if failure else '')
            print(f'{row["name"]:<12} {row["verdict"]:<7} {detail}'.rstrip())
    verdicts = [row['verdict'] for row in report['scenarios']]
    return 2 if 'INVALID' in verdicts else int('FAIL' in verdicts)


if __name__ == '__main__':
    raise SystemExit(main())
