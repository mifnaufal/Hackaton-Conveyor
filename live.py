"""Live A/B sorter console: operate the virtual conveyor while a native controller decides."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import random
import subprocess
import threading

from lab import VARIANTS, InvalidRun, ROOT, host_command, start_controller
from plant import CELLS, DIVERTER, JAM_CELL, LANE_CAPACITY, RULES, SCANNER, SCENARIOS, Bench

MANUAL_TICK = 0.5   # seconds per tick when you operate the machine
TEST_TICK = 0.3     # seconds per tick while a scripted test runs
STATE_TEXT = {
    'STOPPED': 'Belt stopped.',
    'RUNNING': 'Belt running.',
    'HOLDING': 'Holding: the box at the diverter waits because its lane is full.',
    'JAMMED': 'Jam detected: a tracked box never reached the diverter. Belt stopped.',
    'READY': 'Reset accepted. Waiting for a new START.',
}
VARIANT_TEXT = {
    'fixed': 'Correct controller',
    'restart-bug': 'Bug: restarts by itself after RESET',
    'sort-bug': 'Bug: sorts each box by the label of the box behind it',
}



def incidents(failures):
    """Count rule breaks as incidents. A belt that keeps running when it must not breaks the rule on every
    tick, but that is one incident; every other break (each box, each STOP press) counts on its own."""
    seen = {(f['rule'], f['tick']) for f in failures}
    return sum(f['rule'] != 'unexpected-start' or ('unexpected-start', f['tick'] - 1) not in seen for f in failures)


def page_meta():
    """What the live page and the offline replay need to draw and explain the machine."""
    return dict(cells=CELLS, scanner=SCANNER, diverter=DIVERTER, jam_cell=JAM_CELL, capacity=LANE_CAPACITY,
                rules=RULES, variants=VARIANT_TEXT, manual_tick=MANUAL_TICK, test_tick=TEST_TICK,
                scenarios=[dict(name=n, title=s['title'], story=s['story']) for n, s in SCENARIOS.items()])


class Machine:
    """One controller session driving one bench, plus what the page needs to tell the story."""

    def __init__(self, controller, variant, prefill=None, seed=1):
        self.controller = controller
        self.variant = variant
        self.bench = Bench(controller.exchange, prefill)
        self.events = deque(maxlen=40)
        self.auto_feed = False
        self.rng = random.Random(seed)
        self.test = None         # running or finished scripted test
        self.last_row = None

    def log(self, kind, text, tick=None):
        self.events.appendleft(dict(tick=self.bench.tick if tick is None else tick, kind=kind, text=text))

    def act(self, action):
        if self.test and self.test['status'] == 'running':
            raise ValueError('A test is running. Wait for it to finish.')
        b = self.bench
        if action == 'hold':
            action = 'release' if b.hold_start else 'hold'
        if action == 'auto':
            self.auto_feed = not self.auto_feed
            self.log('operator', 'Auto feed on: random A/B boxes arrive at the infeed.' if self.auto_feed
                     else 'Auto feed off.')
            return
        result = b.act(action)
        if action == 'clear':
            text = f'Jam cleared by hand: removed {len(result)} box(es) between scanner and diverter.'
        elif action.startswith('feed'):
            text = f'Box #{result["id"]} ({result["label"]}) placed on the infeed.'
        elif action.startswith('unload'):
            text = f'Lane {action[-1]} emptied ({result} boxes taken away).'
        elif action == 'reset':
            text = 'RESET pressed' + (' while START is still held.' if b.hold_start else '.')
        else:
            text = {'start': 'START pressed.', 'stop': 'STOP pressed.', 'hold': 'START stuck on (held down).',
                    'release': 'START released.',
                    'jam': 'Test fault: a box will get stuck in the middle of the belt.'}[action]
        self.log('fault' if action in ('jam', 'clear') else 'operator', text)

    def advance(self):
        b = self.bench
        if self.test and self.test['status'] == 'running':
            scenario = SCENARIOS[self.test['name']]
            for action in scenario['actions'].get(b.tick + 1, []):
                try:
                    self.act_scripted(action)
                except ValueError:
                    pass
        elif self.auto_feed and b.plant.belt[0] is None and self.rng.random() < 0.75:
            box = b.plant.feed(self.rng.choice('AB'))
            b.fed += 1
            self.log('plant', f'Box #{box["id"]} ({box["label"]}) arrives at the infeed.', b.tick + 1)
        previous = b.state
        row = b.step()
        self.last_row = row
        if row['state'] != previous:
            self.log('controller', f'{previous} → {row["state"]}. {STATE_TEXT[row["state"]]}')
        if row['exited']:
            e = row['exited']
            ok = e['label'] == e['lane']
            self.log('plant' if ok else 'violation',
                     f'Box #{e["id"]} ({e["label"]}) went to lane {e["lane"]} ' + ('✓' if ok else '✗ WRONG LANE'))
        for f in row['failures']:
            if f['rule'] != 'wrong-lane':
                self.log('violation', f'RULE BROKEN: {f["message"]}')
        if self.test and self.test['status'] == 'running' and b.tick >= SCENARIOS[self.test['name']]['ticks']:
            self.finish_test()

    def act_scripted(self, action):
        label = {'start': 'START pressed.', 'stop': 'STOP pressed.', 'reset': 'RESET pressed.',
                 'hold': 'START stuck on (held down).', 'release': 'START released.',
                 'jam': 'Test fault: a box will get stuck mid-belt.', 'clear': 'Jam cleared by hand.',
                 'unloadA': 'Lane A emptied.', 'unloadB': 'Lane B emptied.'}
        result = self.bench.act(action)
        if action.startswith('feed'):
            self.log('plant', f'Box #{result["id"]} ({result["label"]}) placed on the infeed.', self.bench.tick + 1)
        else:
            self.log('fault' if action in ('jam', 'clear') else 'operator', label[action], self.bench.tick + 1)

    def start_test(self, name):
        self.test = dict(name=name, status='running', first_failure=None)
        self.auto_feed = False
        self.log('info', f'Test started: {SCENARIOS[name]["title"]}. {SCENARIOS[name]["story"]}')

    def finish_test(self):
        scenario = SCENARIOS[self.test['name']]
        b = self.bench
        first = b.failures[0] if b.failures else scenario['goal'](b)
        self.test.update(status='FAIL' if first else 'PASS', first_failure=first)
        self.log('violation' if first else 'info',
                 f'Test {"FAILED" if first else "PASSED"}: {scenario["title"]}.' +
                 (f' {first["message"]}' if first else ''))

    def snapshot(self):
        b = self.bench
        test = None
        if self.test:
            s = SCENARIOS[self.test['name']]
            test = self.test | dict(title=s['title'], story=s['story'], ticks=s['ticks'], tick=b.tick)
        return dict(tick=b.tick, motor=b.motor, divert=b.divert, state=b.state, track=b.track, frame=b.frame,
                    output=b.output, hold_start=b.hold_start, auto_feed=self.auto_feed, variant=self.variant,
                    correct=b.monitor.correct, wrong=b.monitor.wrong, failures=b.failures[-6:],
                    incidents=incidents(b.failures),
                    awaiting_start=b.monitor.awaiting_start, test=test, events=list(self.events),
                    **b.plant.snapshot())


# Named QNX guests. Each needs <ssh_dir>/lab_identity and a known_hosts file holding the
# guest's verified host key; StrictHostKeyChecking stays on, so an unknown key is refused.
TARGETS = {
    'qemu': dict(guest='root@127.0.0.1', port=2240, ssh_dir='build/qnx-qemu/ssh'),
    'vbox': dict(guest='root@192.168.56.101', port=22, ssh_dir='build/qnx-vbox-native'),
}
REMOTE_DIR = '/tmp/conveyor-live'


def openssh_tools():
    """Prefer Windows' bundled OpenSSH there; otherwise use ssh/scp from PATH."""
    if os.name == 'nt':
        tools = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/OpenSSH'
        if (tools / 'ssh.exe').exists():
            return str(tools / 'ssh.exe'), str(tools / 'scp.exe')
    return 'ssh', 'scp'


def ssh_commands(guest, port, ssh_dir, tools=('ssh', 'scp')):
    """Build the ssh prefix and scp prefix for one guest (pure; no I/O)."""
    folder = Path(ssh_dir)
    if not folder.is_absolute():
        folder = ROOT / folder
    flags = ['-i', str(folder / 'lab_identity'), '-o', 'IdentitiesOnly=yes',
             '-o', f'UserKnownHostsFile={folder.as_posix()}/known_hosts', '-o', 'StrictHostKeyChecking=yes',
             '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=3',
             # Windows OpenSSH reports "Corrupted MAC on input" against the QNX sshd with its defaults.
             '-o', 'MACs=hmac-sha2-256-etm@openssh.com', '-c', 'aes128-ctr']
    ssh = [tools[0], '-T', '-p', str(port), *flags, guest]
    scp = [tools[1], '-O', '-P', str(port), *flags]
    return ssh, scp


def remote_binary(variant):
    return f'{REMOTE_DIR}/controller' + ('' if variant == 'fixed' else f'-{variant}')


def guest_launcher(guest, port, ssh_dir):
    """Check the guest is QNX 8.0.0, upload every build, and return (launch, version)."""
    ssh, scp = ssh_commands(guest, port, ssh_dir, openssh_tools())
    try:
        version = subprocess.check_output([*ssh, 'uname -a'], text=True, timeout=10).strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise InvalidRun(f'Cannot reach the QNX guest at {guest} port {port} over SSH. Is the guest running? '
                         'For QEMU: QNX_QEMU_HEADLESS=1 qemu/run-qnx-qemu.sh (see README).') from exc
    if not version.startswith('QNX ') or ' 8.0.0 ' not in version:
        raise InvalidRun(f'Expected a QNX 8.0.0 guest, got {version!r}')
    binaries = [ROOT / 'build/qnx' / Path(remote_binary(v)).name for v in VARIANTS]
    subprocess.run([*ssh, f'mkdir -p {REMOTE_DIR}'], check=True, timeout=10)
    subprocess.run([*scp, *map(str, binaries), f'{guest}:{REMOTE_DIR}/'], check=True, timeout=30)
    subprocess.run([*ssh, 'chmod 700 ' + ' '.join(remote_binary(v) for v in VARIANTS)], check=True, timeout=10)
    return (lambda variant: [*ssh, f'exec {remote_binary(variant)}']), version


class Console:
    """The controller process and machine the page talks to; restartable with any build."""

    def __init__(self, launch, platform):
        self.launch, self.platform = launch, platform
        self.process = self.machine = None
        self.session = 0
        self.report = {v: {} for v in VARIANTS}   # variant -> scenario -> verdict summary
        self.queue = []                            # scenarios still to run for "Run all tests"

    def start(self, variant, prefill=None):
        self.stop()
        process, controller = start_controller(self.launch(variant), self.platform, variant)
        self.process = process
        self.session += 1
        self.machine = Machine(controller, variant, prefill, seed=self.session)
        self.machine.log('info', f'Controller session started: {VARIANT_TEXT[variant]}.')

    def run_test(self, name):
        self.start(self.machine.variant if self.machine else 'fixed', SCENARIOS[name]['prefill'])
        self.machine.start_test(name)

    def tick(self):
        m = self.machine
        m.advance()
        if m.test and m.test['status'] in ('PASS', 'FAIL') and not m.test.get('recorded'):
            m.test['recorded'] = True
            self.report[m.variant][m.test['name']] = dict(verdict=m.test['status'], first_failure=m.test['first_failure'])
            if self.queue:
                self.run_test(self.queue.pop(0))

    def stop(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)
            for pipe in (self.process.stdin, self.process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
        self.process = None


def serve(console, version, port):
    mutex = threading.Lock()
    done = threading.Event()
    failure = None

    def simulate():
        nonlocal failure
        while True:
            with mutex:
                m = console.machine
                testing = bool(m and m.test and m.test['status'] == 'running')
            if done.wait(TEST_TICK if testing else MANUAL_TICK):
                return
            with mutex:
                if failure or console.machine is None:
                    continue
                try:
                    console.tick()
                except (OSError, InvalidRun, subprocess.SubprocessError) as exc:
                    failure = str(exc)

    meta = page_meta()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def send(self, status, data, kind='application/json'):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == '/':
                self.send(200, (ROOT / 'live.html').read_bytes(), 'text/html; charset=utf-8')
            elif self.path == '/sorter_view.js':
                self.send(200, (ROOT / 'sorter_view.js').read_bytes(), 'text/javascript; charset=utf-8')
            elif self.path == '/meta':
                self.send(200, meta)
            elif self.path == '/state':
                with mutex:
                    data = (console.machine.snapshot() if console.machine else {}) | {
                        'version': version, 'platform': console.platform, 'session': console.session,
                        'report': console.report, 'queued': list(console.queue), 'error': failure}
                self.send(200, data)
            else:
                self.send(404, {'error': 'Not found'})

        def do_POST(self):
            nonlocal failure
            if self.headers.get('Origin') != origin:
                self.send(403, {'error': 'Only this local console can send commands.'})
                return
            parts = self.path.strip('/').split('/')
            with mutex:
                result = self.route(parts)
            self.send(*result)

        def route(self, parts):
            nonlocal failure
            if parts[0] != 'control' or len(parts) not in (2, 3):
                return 404, {'error': 'Not found'}
            try:
                if parts[1:2] == ['build'] and len(parts) == 3 and parts[2] in VARIANTS:
                    console.queue.clear()
                    console.start(parts[2])
                elif parts[1:2] == ['test'] and len(parts) == 3 and (parts[2] in SCENARIOS or parts[2] == 'all'):
                    names = list(SCENARIOS) if parts[2] == 'all' else [parts[2]]
                    console.queue[:] = names[1:]
                    console.run_test(names[0])
                elif len(parts) == 2 and not failure:
                    console.machine.act(parts[1])
                    return 200, {'ok': True}
                elif len(parts) == 2:
                    return 503, {'error': failure}
                else:
                    return 404, {'error': 'Not found'}
            except ValueError as exc:
                return 409, {'error': str(exc)}
            except (OSError, InvalidRun, subprocess.SubprocessError) as exc:
                failure = f'Could not start the controller: {exc}'
                return 503, {'error': failure}
            failure = None
            return 200, {'ok': True}

    with ThreadingHTTPServer(('127.0.0.1', port), Handler) as http:
        origin = f'http://127.0.0.1:{http.server_port}'
        worker = threading.Thread(target=simulate, daemon=True)
        worker.start()
        print(f'Live conveyor: {origin}/ | {version}', flush=True)
        try:
            http.serve_forever()
        finally:
            done.set()
            worker.join(timeout=4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', action='store_true', help='Explicitly use a host build instead of QNX')
    parser.add_argument('--port', type=int, default=8765, help='Loopback port for the web console')
    parser.add_argument('--variant', choices=VARIANTS, default='fixed',
                        help='Controller build to start with (switchable from the page)')
    parser.add_argument('--target', choices=sorted(TARGETS), default='qemu',
                        help='QNX guest preset (default: qemu at 127.0.0.1:2240)')
    parser.add_argument('--guest', help='Override the preset ssh destination, e.g. root@127.0.0.1')
    parser.add_argument('--ssh-port', type=int, help='Override the preset guest ssh port')
    parser.add_argument('--ssh-dir', help='Override the folder holding lab_identity and known_hosts')
    args = parser.parse_args()
    target = TARGETS[args.target]
    console = None
    try:
        if args.host:
            console = Console(host_command, 'host')
            version = 'Development host — NOT QNX'
        else:
            launch, version = guest_launcher(args.guest or target['guest'], args.ssh_port or target['port'],
                                             args.ssh_dir or target['ssh_dir'])
            console = Console(launch, 'qnx')
        console.start(args.variant)
        serve(console, version, args.port)
    except KeyboardInterrupt:
        return 0
    except (OSError, InvalidRun, subprocess.SubprocessError) as exc:
        print(f'Live conveyor could not start: {exc}', flush=True)
        return 2
    finally:
        if console is not None:
            console.stop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
