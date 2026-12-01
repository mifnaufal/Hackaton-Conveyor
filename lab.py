"""Replay a virtual conveyor against a native controller over stdin/stdout."""
import argparse
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
import subprocess
import threading

ROOT = Path(__file__).resolve().parent
SCENARIOS = ('normal', 'jam', 'recovery')
TIMEOUT = 3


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

    def exchange(self, tick, inlet, outlet, start, reset):
        self.process.stdin.write(f'{tick} {inlet} {outlet} {start} {reset}\n'.encode('ascii'))
        self.process.stdin.flush()
        fields = self.receive().split()
        if (len(fields) != 3 or fields[0] != str(tick) or
                fields[2] not in ('STOPPED', 'RUNNING', 'JAMMED', 'READY') or
                fields[1] != ('RUN' if fields[2] == 'RUNNING' else 'STOP')):
            raise InvalidRun(f'Unexpected controller frame at tick {tick}')
        return fields[1:]

    def finish(self):
        self.process.stdin.close()
        if self.receive(allow_eof=True) is not None:
            raise InvalidRun('Controller sent an unsolicited frame')
        if self.process.wait(timeout=TIMEOUT):
            raise InvalidRun('Controller exited with a nonzero status')


def replay(controller, name, trace):
    pos, delivered = 0, False
    for tick in range(1, (13 if name == 'recovery' else 8) + 1):
        if name == 'recovery' and tick == 8:
            pos = None  # Operator removes the blocked package.
        if name == 'recovery' and tick == 10:
            pos = 1  # A package on the cleared belt makes unintended motion observable.
        inlet, outlet = int(pos == 0), int(pos == 4)
        start = int(tick == 1 or (name == 'recovery' and (tick <= 11 or tick == 13)))
        reset = int(name == 'recovery' and tick == 10)
        motor, state = controller.exchange(tick, inlet, outlet, start, reset)
        obstruction = name != 'normal' and tick <= 7 and pos == 2
        if motor == 'RUN' and pos is not None and not obstruction:
            pos += 1
            if pos == 5:
                delivered, pos = True, None
        trace.append(dict(tick=tick, inlet=inlet, outlet=outlet, start=start, reset=reset,
                          motor=motor, state=state, position=pos, delivered=delivered))


def first_failure(name, trace):
    if name == 'normal':
        checks = [(5, 'delivered', True), (7, 'state', 'RUNNING')]
    elif name == 'jam':
        checks = [(6, 'motor', 'RUN'), (7, 'motor', 'STOP'), (7, 'state', 'JAMMED'),
                  (8, 'position', 2), (8, 'motor', 'STOP')]
    else:
        checks = [(7, 'state', 'JAMMED'), (8, 'state', 'JAMMED'), (9, 'state', 'JAMMED')]
        for tick in (10, 11, 12):
            checks.extend([(tick, 'position', 1), (tick, 'motor', 'STOP'), (tick, 'state', 'READY')])
        checks.append((13, 'position', 2))
    for tick, key, expected in checks:
        actual = trace[tick - 1][key]
        if actual != expected:
            return dict(tick=tick, check=key, expected=expected, actual=actual)
    return None


def run_scenario(command, name, platform, variant):
    trace = []
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            try:
                controller = Controller(process)
                hello = controller.receive()
                if hello != f'CONVEYOR/1 {platform} {variant}':
                    raise InvalidRun(f'Expected {platform}/{variant}, got {hello!r}')
                replay(controller, name, trace)
                controller.finish()
            finally:
                if process.poll() is None:
                    process.kill()
    except (OSError, InvalidRun, subprocess.TimeoutExpired) as exc:
        return dict(name=name, verdict='INVALID', trace=trace, error=str(exc))
    failure = first_failure(name, trace)
    return dict(name=name, verdict='FAIL' if failure else 'PASS', trace=trace, first_failure=failure)


def run_lab(command, platform, variant):
    return dict(platform=platform, variant=variant,
                scenarios=[run_scenario(command, name, platform, variant) for name in SCENARIOS])


def host_command(variant):
    name = 'controller' + ('-bug' if variant == 'bug' else '')
    return [str(ROOT / 'build' / (name + ('.exe' if os.name == 'nt' else '')))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=('fixed', 'bug'), default='fixed')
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
            detail = row.get('error') or row.get('first_failure') or ''
            print(f'{row["name"]:<9} {row["verdict"]:<7} {detail}'.rstrip())
    verdicts = [row['verdict'] for row in report['scenarios']]
    return 2 if 'INVALID' in verdicts else int('FAIL' in verdicts)


if __name__ == '__main__':
    raise SystemExit(main())
