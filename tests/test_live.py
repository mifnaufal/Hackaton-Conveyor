import unittest

from lab import ROOT, host_command, start_controller
from live import TARGETS, Console, Machine, incidents, ssh_commands
from plant import SCENARIOS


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


class ConsoleTest(unittest.TestCase):
    def console(self, variant):
        console = Console(host_command, 'host')
        self.addCleanup(console.stop)
        console.start(variant)
        return console

    def run_live_test(self, console, name):
        console.run_test(name)
        for _ in range(SCENARIOS[name]['ticks']):
            console.tick()
        return console.report[console.machine.variant][name]

    def test_live_tests_give_the_same_verdicts_as_lab(self):
        expected = {('fixed', 'stuck-start'): 'PASS', ('restart-bug', 'stuck-start'): 'FAIL',
                    ('fixed', 'sort'): 'PASS', ('sort-bug', 'sort'): 'FAIL', ('fixed', 'lane-full'): 'PASS'}
        for (variant, name), verdict in expected.items():
            with self.subTest(variant=variant, scenario=name):
                result = self.run_live_test(self.console(variant), name)
                self.assertEqual(result['verdict'], verdict, result['first_failure'])

    def test_restart_bug_failure_names_the_rule_and_tick(self):
        result = self.run_live_test(self.console('restart-bug'), 'stuck-start')
        self.assertEqual((result['first_failure']['rule'], result['first_failure']['tick']), ('unexpected-start', 10))

    def test_manual_controls_are_locked_while_a_test_runs(self):
        console = self.console('fixed')
        console.run_test('sort')
        with self.assertRaises(ValueError):
            console.machine.act('stop')

    def test_auto_feed_sorts_random_boxes_correctly_with_the_fixed_build(self):
        console = self.console('fixed')
        m = console.machine
        m.act('auto')
        m.act('start')
        for _ in range(60):
            console.tick()
            if m.bench.plant.lanes['A'] and len(m.bench.plant.lanes['A']) >= 3:
                m.act('unloadA')
            if len(m.bench.plant.lanes['B']) >= 3:
                m.act('unloadB')
        snap = m.snapshot()
        self.assertGreaterEqual(snap['correct'], 20)
        self.assertEqual((snap['wrong'], snap['failures']), (0, []))

    def test_one_unexpected_restart_counts_as_one_incident_however_long_it_runs(self):
        console = self.console('restart-bug')
        m = console.machine
        for action in ('feedA', 'start'):
            m.act(action)
        console.tick()
        m.act('jam')
        while m.snapshot()['state'] != 'JAMMED':
            console.tick()
        for action in ('hold', 'clear', 'reset'):
            m.act(action)
        for _ in range(12):
            console.tick()
        snap = m.snapshot()
        self.assertGreater(len(m.bench.failures), 6)
        self.assertEqual(snap['incidents'], 1)

    def test_every_box_in_the_wrong_lane_is_its_own_incident(self):
        failures = [dict(rule='wrong-lane', tick=t) for t in (7, 8, 9)]
        self.assertEqual(incidents(failures), 3)
        self.assertEqual(incidents([dict(rule='unexpected-start', tick=t) for t in (10, 11, 12)]), 1)

    def test_snapshot_has_what_the_page_draws(self):
        console = self.console('fixed')
        console.machine.act('feedA')
        console.machine.act('start')
        console.tick()
        snap = console.machine.snapshot()
        self.assertEqual(snap['belt'][1], [1, 'A'])
        self.assertEqual(snap['frame'], '1 0 0 0 0 0 1 0 0')
        self.assertEqual(snap['output'], '1 RUN B RUNNING .....')
        self.assertEqual(snap['lanes'], {'A': [], 'B': []})


class StartControllerTest(unittest.TestCase):
    def test_banner_must_match_variant(self):
        process, controller = start_controller(host_command('sort-bug'), 'host', 'sort-bug')
        with process:
            machine = Machine(controller, 'sort-bug')
            self.assertEqual(machine.variant, 'sort-bug')
            process.kill()
