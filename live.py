"""Local interactive conveyor driven by the native lab controller."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import time

from lab import Controller, InvalidRun, ROOT, host_command


class Machine:
    def __init__(self, controller):
        self.controller = controller
        self.tick = 0
        self.position = 0
        self.delivered = 0
        self.blocked = False
        self.start = self.reset = False
        self.last_start = False
        self.motor, self.state = 'STOP', 'STOPPED'
        self.input = self.output = ''
        self.inlet = self.outlet = 0

    def act(self, action):
        if action == 'start':
            self.start = True
        elif action == 'jam':
            if self.position is None or self.position > 2:
                raise ValueError('Load a box before the jam point first.')
            self.blocked = True
        elif action == 'clear':
            self.blocked = False
        elif action == 'reset':
            if self.blocked:
                raise ValueError('Clear the obstruction first.')
            self.reset = True
        elif action == 'load':
            if self.position is not None:
                raise ValueError('Only one box fits on this test bench.')
            self.position = 0
        else:
            raise ValueError('Unknown control.')

    def advance(self):
        tick = self.tick + 1
        inlet, outlet = int(self.position == 0), int(self.position == 4)
        start = int(self.start and not self.last_start and not self.reset)
        reset = int(self.reset)
        motor, state = self.controller.exchange(tick, inlet, outlet, start, reset)
        self.tick, self.inlet, self.outlet = tick, inlet, outlet
        if start:
            self.start = False
        self.reset = False
        self.last_start = bool(start)
        self.input = f'{tick} {inlet} {outlet} {start} {reset}'
        self.output = f'{tick} {motor} {state}'
        self.motor, self.state = motor, state
        if motor == 'RUN' and self.position is not None and not (self.blocked and self.position == 2):
            self.position += 1
            if self.position == 5:
                self.position = None
                self.delivered += 1

    def snapshot(self):
        return {name: getattr(self, name) for name in ('tick', 'position', 'delivered', 'blocked', 'motor', 'state',
                                                      'input', 'output', 'inlet', 'outlet')}


# Named QNX guests. Each needs <ssh_dir>/lab_identity and a known_hosts file holding the
# guest's verified host key; StrictHostKeyChecking stays on, so an unknown key is refused.
TARGETS = {
    'qemu': dict(guest='root@127.0.0.1', port=2240, ssh_dir='build/qnx-qemu/ssh'),
    'vbox': dict(guest='root@192.168.56.101', port=22, ssh_dir='build/qnx-vbox-native'),
}
REMOTE_BINARY = '/tmp/conveyor-live-controller'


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


def guest_controller(guest, port, ssh_dir):
    ssh, scp = ssh_commands(guest, port, ssh_dir, openssh_tools())
    version = subprocess.check_output([*ssh, 'uname -a'], text=True, timeout=10).strip()
    if not version.startswith('QNX ') or ' 8.0.0 ' not in version:
        raise InvalidRun(f'Expected a QNX 8.0.0 guest, got {version!r}')
    subprocess.run([*scp, str(ROOT / 'build/qnx/controller'), f'{guest}:{REMOTE_BINARY}'], check=True, timeout=15)
    return [*ssh, f'chmod 700 {REMOTE_BINARY} && exec {REMOTE_BINARY}'], version


def serve(machine, version, port):
    mutex = threading.Lock()
    done = threading.Event()
    failure = None
    page = (ROOT / 'live.html').read_bytes()

    def simulate():
        nonlocal failure
        while not done.wait(0.48):
            with mutex:
                try:
                    machine.advance()
                except (OSError, InvalidRun) as exc:
                    failure = str(exc)
                    return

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
                self.send(200, page, 'text/html; charset=utf-8')
            elif self.path == '/state':
                with mutex:
                    data = machine.snapshot() | {'version': version, 'error': failure}
                self.send(200, data)
            else:
                self.send(404, {'error': 'Not found'})

        def do_POST(self):
            if self.headers.get('Origin') != origin:
                self.send(403, {'error': 'Only this local console can send commands.'})
                return
            if not self.path.startswith('/control/'):
                self.send(404, {'error': 'Not found'})
                return
            with mutex:
                if failure:
                    result = (503, {'error': failure})
                else:
                    try:
                        machine.act(self.path.split('/')[-1])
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
    parser.add_argument('--target', choices=sorted(TARGETS), default='qemu',
                        help='QNX guest preset (default: qemu at 127.0.0.1:2240)')
    parser.add_argument('--guest', help='Override the preset ssh destination, e.g. root@127.0.0.1')
    parser.add_argument('--ssh-port', type=int, help='Override the preset guest ssh port')
    parser.add_argument('--ssh-dir', help='Override the folder holding lab_identity and known_hosts')
    args = parser.parse_args()
    target = TARGETS[args.target]
    guest = args.guest or target['guest']
    ssh_port = args.ssh_port or target['port']
    ssh_dir = args.ssh_dir or target['ssh_dir']
    try:
        if args.host:
            command, version = host_command('fixed'), 'Development host — NOT QNX'
        else:
            command, version = guest_controller(guest, ssh_port, ssh_dir)
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            try:
                controller = Controller(process)
                platform = 'host' if args.host else 'qnx'
                if controller.receive() != f'CONVEYOR/1 {platform} fixed':
                    raise InvalidRun('Controller platform or build does not match')
                serve(Machine(controller), version, args.port)
            finally:
                if process.poll() is None:
                    process.kill()
    except KeyboardInterrupt:
        return 0
    except (OSError, InvalidRun, subprocess.SubprocessError) as exc:
        print(f'Live conveyor could not start: {exc}', flush=True)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
