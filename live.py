"""Local interactive conveyor driven by the native lab controller."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading

from lab import Controller, InvalidRun, ROOT, host_command

TICK_SECONDS = 0.48
TRANSITIONS = {
    'RUNNING': 'Controller started the belt.',
    'JAMMED': 'Box did not reach the outlet photo-eye within 6 ticks: controller stopped the belt.',
    'READY': 'Reset accepted: controller must now wait for a new START.',
    'STOPPED': 'Controller stopped the belt.',
}


class Machine:
    """Plant model: one belt, one box, two photo-eyes, one drive motor.

    The controller only sees the sensor frame and answers RUN or STOP; this model turns that
    answer into box motion and the next sensor readings. It also watches one safety rule:
    after RESET, the motor must not run until START goes from released to pressed again.
    """

    def __init__(self, controller, variant='fixed'):
        self.controller = controller
        self.variant = variant
        self.tick = 0
        self.position = 0
        self.delivered = 0
        self.blocked = False
        self.start = self.reset = False
        self.last_start = False
        self.hold_start = False
        self.motor, self.state = 'STOP', 'STOPPED'
        self.input = self.output = ''
        self.inlet = self.outlet = 0
        self.awaiting_start = False
        self.resets = 0
        self.violation = None
        self.events = deque(maxlen=14)
        # Guided-scenario milestones, kept here so a page reload shows the same progress.
        self.progress = dict(jam=False, hold=False, jammed=False, cleared=False, reset=False, reset_held=False)

    def log(self, kind, text):
        self.events.appendleft(dict(tick=self.tick, kind=kind, text=text))

    def act(self, action):
        if action == 'start':
            self.start = True
            self.log('operator', 'START pressed.')
        elif action == 'hold':
            self.hold_start = not self.hold_start
            self.log('operator', 'START held down (stuck button / maintained run signal).' if self.hold_start
                     else 'START released.')
        elif action == 'jam':
            if self.position is None or self.position > 2:
                raise ValueError('Load a box before the jam point first.')
            self.blocked = True
            self.log('fault', 'Test fault: obstruction placed on the belt.')
        elif action == 'clear':
            self.blocked = False
            self.log('fault', 'Obstruction removed.')
        elif action == 'reset':
            if self.blocked:
                raise ValueError('Clear the obstruction first.')
            self.reset = True
            self.log('operator', 'RESET pressed' + (' while START is still held.' if self.hold_start else '.'))
        elif action == 'load':
            if self.position is not None:
                raise ValueError('Only one box fits on this test bench.')
            self.position = 0
            self.log('operator', 'New box placed at the inlet.')
        else:
            raise ValueError('Unknown control.')

    def advance(self):
        tick = self.tick + 1
        inlet, outlet = int(self.position == 0), int(self.position == 4)
        if self.hold_start:
            start = 1
        else:
            start = int(self.start and not self.last_start and not self.reset)
        reset = int(self.reset)
        motor, state = self.controller.exchange(tick, inlet, outlet, start, reset)
        new_start = bool(start) and not self.last_start
        self.tick, self.inlet, self.outlet = tick, inlet, outlet
        if start:
            self.start = False
        self.reset = False
        self.last_start = bool(start)
        self.input = f'{tick} {inlet} {outlet} {start} {reset}'
        self.output = f'{tick} {motor} {state}'
        if state != self.state:
            self.log('controller', f'{self.state} → {state}, motor {motor}. {TRANSITIONS[state]}')
        self.motor, self.state = motor, state

        p = self.progress
        p['jam'] |= self.blocked
        p['hold'] |= self.hold_start
        p['jammed'] |= state == 'JAMMED'
        p['cleared'] |= p['jammed'] and not self.blocked
        if reset and not p['reset']:
            p['reset'], p['reset_held'] = True, bool(start)

        if reset:
            self.resets += 1
            self.awaiting_start = True
        elif new_start:
            self.awaiting_start = False
        if motor == 'RUN' and self.awaiting_start and self.violation is None:
            self.violation = dict(tick=tick, input=self.input, output=self.output)
            self.log('violation', 'UNEXPECTED START-UP: motor RUN after RESET without a new START press.')

        if motor == 'RUN' and self.position is not None and not (self.blocked and self.position == 2):
            self.position += 1
            if self.position == 5:
                self.position = None
                self.delivered += 1
                self.log('plant', 'Box passed the outlet photo-eye: delivered.')

    def snapshot(self):
        names = ('tick', 'position', 'delivered', 'blocked', 'motor', 'state', 'input', 'output', 'inlet',
                 'outlet', 'variant', 'hold_start', 'awaiting_start', 'resets', 'violation', 'progress')
        return {name: getattr(self, name) for name in names} | {'events': list(self.events)}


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


def guest_launcher(guest, port, ssh_dir):
    """Check the guest is QNX 8.0.0, upload both builds, and return (launch, version)."""
    ssh, scp = ssh_commands(guest, port, ssh_dir, openssh_tools())
    version = subprocess.check_output([*ssh, 'uname -a'], text=True, timeout=10).strip()
    if not version.startswith('QNX ') or ' 8.0.0 ' not in version:
        raise InvalidRun(f'Expected a QNX 8.0.0 guest, got {version!r}')
    subprocess.run([*ssh, f'mkdir -p {REMOTE_DIR}'], check=True, timeout=10)
    subprocess.run([*scp, str(ROOT / 'build/qnx/controller'), str(ROOT / 'build/qnx/controller-bug'),
                    f'{guest}:{REMOTE_DIR}/'], check=True, timeout=20)
    subprocess.run([*ssh, f'chmod 700 {REMOTE_DIR}/controller {REMOTE_DIR}/controller-bug'], check=True, timeout=10)

    def launch(variant):
        return [*ssh, f'exec {REMOTE_DIR}/controller' + ('-bug' if variant == 'bug' else '')]
    return launch, version


class Bench:
    """One controller process plus the machine it drives; restartable with either build."""

    def __init__(self, launch, platform):
        self.launch, self.platform = launch, platform
        self.process = self.machine = None
        self.session = 0

    def start(self, variant):
        self.stop()
        process = subprocess.Popen(self.launch(variant), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            controller = Controller(process)
            hello = controller.receive()
            if hello != f'CONVEYOR/1 {self.platform} {variant}':
                raise InvalidRun(f'Expected {self.platform}/{variant} controller, got {hello!r}')
        except BaseException:
            process.kill()
            process.wait()
            raise
        self.process, self.machine = process, Machine(controller, variant)
        self.session += 1
        self.machine.log('info', f'Session started with the {variant} build.')

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=5)
        self.process = None


def serve(bench, version, port):
    mutex = threading.Lock()
    done = threading.Event()
    failure = None

    def simulate():
        nonlocal failure
        while not done.wait(TICK_SECONDS):
            with mutex:
                if failure or bench.machine is None:
                    continue
                try:
                    bench.machine.advance()
                except (OSError, InvalidRun) as exc:
                    failure = str(exc)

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
            elif self.path == '/state':
                with mutex:
                    data = (bench.machine.snapshot() if bench.machine else {}) | {
                        'version': version, 'platform': bench.platform, 'session': bench.session,
                        'tick_seconds': TICK_SECONDS, 'error': failure}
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
                if parts[:2] == ['control', 'build'] and len(parts) == 3 and parts[2] in ('fixed', 'bug'):
                    try:
                        bench.start(parts[2])
                    except (OSError, InvalidRun, subprocess.SubprocessError) as exc:
                        failure = f'Could not start the {parts[2]} build: {exc}'
                        result = (503, {'error': failure})
                    else:
                        failure = None
                        result = (200, {'ok': True})
                elif parts[0] != 'control' or len(parts) != 2:
                    result = (404, {'error': 'Not found'})
                elif failure:
                    result = (503, {'error': failure})
                else:
                    try:
                        bench.machine.act(parts[1])
                    except ValueError as exc:
                        result = (409, {'error': str(exc)})
                    else:
                        result = (200, {'ok': True})
            self.send(*result)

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
    parser.add_argument('--variant', choices=('fixed', 'bug'), default='fixed',
                        help='Controller build to start with (switchable from the page)')
    parser.add_argument('--target', choices=sorted(TARGETS), default='qemu',
                        help='QNX guest preset (default: qemu at 127.0.0.1:2240)')
    parser.add_argument('--guest', help='Override the preset ssh destination, e.g. root@127.0.0.1')
    parser.add_argument('--ssh-port', type=int, help='Override the preset guest ssh port')
    parser.add_argument('--ssh-dir', help='Override the folder holding lab_identity and known_hosts')
    args = parser.parse_args()
    target = TARGETS[args.target]
    bench = None
    try:
        if args.host:
            bench = Bench(host_command, 'host')
            version = 'Development host — NOT QNX'
        else:
            launch, version = guest_launcher(args.guest or target['guest'], args.ssh_port or target['port'],
                                             args.ssh_dir or target['ssh_dir'])
            bench = Bench(launch, 'qnx')
        bench.start(args.variant)
        serve(bench, version, args.port)
    except KeyboardInterrupt:
        return 0
    except (OSError, InvalidRun, subprocess.SubprocessError) as exc:
        print(f'Live conveyor could not start: {exc}', flush=True)
        return 2
    finally:
        if bench is not None:
            bench.stop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
