import subprocess
import unittest

from lab import Controller, ROOT, host_command
from live import TARGETS, Machine, ssh_commands


class GuestCommandTest(unittest.TestCase):
    def test_qemu_preset_uses_loopback_forward_with_strict_host_keys(self):
        target = TARGETS['qemu']
        ssh, scp = ssh_commands(target['guest'], target['port'], target['ssh_dir'])
        self.assertEqual(ssh[:4], ['ssh', '-T', '-p', '2240'])
        self.assertEqual(ssh[-1], 'root@127.0.0.1')
        self.assertEqual(scp[:4], ['scp', '-O', '-P', '2240'])
        self.assertIn('StrictHostKeyChecking=yes', ssh)
        self.assertIn('BatchMode=yes', ssh)
        self.assertIn(str(ROOT / 'build/qnx-qemu/ssh' / 'lab_identity'), ssh)
        self.assertIn(f'UserKnownHostsFile={(ROOT / "build/qnx-qemu/ssh").as_posix()}/known_hosts', ssh)

    def test_overrides_replace_destination_port_and_key_folder(self):
        ssh, scp = ssh_commands('root@10.0.2.15', 22, 'C:/keys/lab', ('ssh.exe', 'scp.exe'))
        self.assertEqual(ssh[:4], ['ssh.exe', '-T', '-p', '22'])
        self.assertEqual(ssh[-1], 'root@10.0.2.15')
        self.assertEqual(scp[0], 'scp.exe')
        self.assertIn('UserKnownHostsFile=C:/keys/lab/known_hosts', ssh)


def held_start_reset(test, variant):
    """Jam the box, hold START through RESET, and return the machine right after RESET."""
    process = subprocess.Popen(host_command(variant), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    test.addCleanup(process.__exit__, None, None, None)  # closes pipes and waits; runs after kill
    test.addCleanup(process.kill)
    controller = Controller(process)
    test.assertEqual(controller.receive(), f'CONVEYOR/1 host {variant}')
    machine = Machine(controller, variant)
    machine.act('jam')
    machine.act('hold')
    for _ in range(8):
        machine.advance()
    test.assertEqual((machine.state, machine.position), ('JAMMED', 2))
    machine.act('clear')
    machine.act('reset')
    machine.advance()
    return machine


class SafetyMonitorTest(unittest.TestCase):
    def test_fixed_build_stays_stopped_after_reset_with_start_held(self):
        machine = held_start_reset(self, 'fixed')
        for _ in range(3):
            machine.advance()
        self.assertEqual((machine.motor, machine.state, machine.position), ('STOP', 'READY', 2))
        self.assertTrue(machine.awaiting_start)
        self.assertIsNone(machine.violation)
        self.assertTrue(all(machine.progress.values()), machine.progress)
        machine.act('hold')  # release
        machine.advance()
        machine.act('start')
        machine.advance()
        self.assertEqual((machine.motor, machine.position), ('RUN', 3))
        self.assertFalse(machine.awaiting_start)
        self.assertIsNone(machine.violation)

    def test_bug_build_restarts_on_reset_and_is_flagged(self):
        machine = held_start_reset(self, 'bug')
        self.assertEqual((machine.motor, machine.state, machine.position), ('RUN', 'RUNNING', 3))
        self.assertEqual(machine.violation['tick'], machine.tick)
        self.assertEqual(machine.violation['output'], f'{machine.tick} RUN RUNNING')
        self.assertEqual(machine.events[0]['kind'], 'violation')


class LiveTest(unittest.TestCase):
    def test_interactive_jam_recovery_with_native_controller(self):
        with subprocess.Popen(host_command('fixed'), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
            controller = Controller(process)
            self.assertEqual(controller.receive(), 'CONVEYOR/1 host fixed')
            machine = Machine(controller)
            machine.advance()
            self.assertEqual((machine.motor, machine.position), ('STOP', 0))
            machine.act('jam')
            machine.act('start')
            for _ in range(7):
                machine.advance()
            self.assertEqual((machine.state, machine.position), ('JAMMED', 2))
            with self.assertRaises(ValueError):
                machine.act('reset')
            machine.act('clear')
            machine.act('reset')
            machine.advance()
            self.assertEqual((machine.state, machine.position), ('READY', 2))
            machine.act('start')
            machine.advance()
            self.assertEqual((machine.motor, machine.position), ('RUN', 3))
            machine.advance()
            machine.advance()
            self.assertEqual(machine.delivered, 1)
            controller.finish()
