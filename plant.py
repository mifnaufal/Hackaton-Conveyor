"""Virtual A/B sorting conveyor, the rules it is judged by, and the scripted test scenarios.

Shared by lab.py (headless runs) and live.py (browser). The controller under test never sees this
model: it only gets one sensor frame per tick and answers RUN/STOP and a diverter position.
"""

CELLS = 7          # belt cells 0..6; boxes are fed at cell 0
SCANNER = 2        # label scanner + photo-eye
DIVERTER = 6       # photo-eye + diverter arm; the box here leaves the belt on the next RUN tick
JAM_CELL = 4       # a test obstruction stops the box in this cell from moving on
LANE_CAPACITY = 4
LANES = ('A', 'B')

RULES = {
    'stop': 'STOP must stop the belt at once.',
    'unexpected-start': 'After STOP or RESET, the belt must stay stopped until START is pressed again.',
    'wrong-lane': 'Every box must end up in the lane printed on it.',
    'overflow': 'A full lane must not receive another box.',
    'jam-not-stopped': 'A jammed belt must be stopped within 3 ticks.',
}
FRAME_FIELDS = ('scan', 'label', 'pe_div', 'full_a', 'full_b', 'start', 'stop', 'reset')
STATES = ('STOPPED', 'RUNNING', 'HOLDING', 'JAMMED', 'READY')


class Plant:
    """The physical side: belt cells, lanes, and an optional obstruction."""

    def __init__(self, prefill=None):
        self.belt = [None] * CELLS
        self.lanes = {lane: [] for lane in LANES}
        self.blocked = False
        self.next_id = 1
        for lane, labels in (prefill or {}).items():
            for label in labels:
                self.lanes[lane].append(self._box(label))

    def _box(self, label):
        box = dict(id=self.next_id, label=label)
        self.next_id += 1
        return box

    def feed(self, label):
        if self.belt[0] is not None:
            return None
        self.belt[0] = self._box(label)
        return self.belt[0]

    def sensors(self):
        box = self.belt[SCANNER]
        return dict(scan=int(box is not None), label=int(box is not None and box['label'] == 'B'),
                    pe_div=int(self.belt[DIVERTER] is not None),
                    full_a=int(len(self.lanes['A']) >= LANE_CAPACITY),
                    full_b=int(len(self.lanes['B']) >= LANE_CAPACITY))

    def run(self, divert):
        """Move the belt one cell. Returns the box that left into a lane, as (box, lane), or None."""
        exited = None
        if self.belt[DIVERTER] is not None:
            exited = (self.belt[DIVERTER], divert)
            self.lanes[divert].append(self.belt[DIVERTER])
            self.belt[DIVERTER] = None
        for i in range(CELLS - 2, -1, -1):
            if self.belt[i] is not None and self.belt[i + 1] is None and not (self.blocked and i == JAM_CELL):
                self.belt[i + 1], self.belt[i] = self.belt[i], None
        return exited

    def stuck(self):
        return self.blocked and self.belt[JAM_CELL] is not None

    def clear_jam(self):
        """The operator removes the obstruction and every box between scanner and diverter."""
        self.blocked = False
        removed = [b for b in self.belt[SCANNER:] if b is not None]
        for i in range(SCANNER, CELLS):
            self.belt[i] = None
        return removed

    def unload(self, lane):
        count = len(self.lanes[lane])
        self.lanes[lane].clear()
        return count

    def snapshot(self):
        return dict(belt=[None if b is None else [b['id'], b['label']] for b in self.belt],
                    lanes={lane: [[b['id'], b['label']] for b in boxes] for lane, boxes in self.lanes.items()},
                    blocked=self.blocked)


class Monitor:
    """Checks every tick against RULES, from what an outside observer can see."""

    def __init__(self):
        self.prev_start = 0
        self.prev_state = 'STOPPED'
        self.awaiting_start = False
        self.stuck_run = 0
        self.correct = self.wrong = 0

    def check(self, tick, frame, motor, state, exited, plant, slipping=False):
        """slipping: the motor ran but the box at the jam point could not move."""
        failures = []

        def fail(rule, expected, actual):
            failures.append(dict(tick=tick, rule=rule, message=RULES[rule], expected=expected, actual=actual))

        new_start = frame['start'] and not self.prev_start
        if frame['stop'] and motor == 'RUN':
            fail('stop', 'STOP', motor)
        reset_accepted = frame['reset'] and self.prev_state == 'JAMMED'
        if frame['stop'] or reset_accepted:
            self.awaiting_start = True
        elif new_start:
            self.awaiting_start = False
        if motor == 'RUN' and self.awaiting_start:
            fail('unexpected-start', 'STOP until a new START', 'RUN')
        if exited:
            box, lane = exited
            if box['label'] == lane:
                self.correct += 1
            else:
                self.wrong += 1
                fail('wrong-lane', f'box {box["id"]} ({box["label"]}) to lane {box["label"]}', f'lane {lane}')
            if len(plant.lanes[lane]) > LANE_CAPACITY:
                fail('overflow', f'lane {lane} holds at most {LANE_CAPACITY}', f'{len(plant.lanes[lane])} boxes')
        self.stuck_run = self.stuck_run + 1 if slipping else 0
        if self.stuck_run == 3:
            fail('jam-not-stopped', 'STOP', 'RUN for 3 ticks against a jam')
        self.prev_start, self.prev_state = frame['start'], state
        return failures


class Bench:
    """Plant + monitor + operator panel, driven one tick at a time against a controller.

    exchange(tick, frame) must send the frame to the controller and return
    (motor, divert, state, track) for that tick.
    """

    def __init__(self, exchange, prefill=None):
        self.exchange = exchange
        self.plant = Plant(prefill)
        self.monitor = Monitor()
        self.tick = 0
        self.hold_start = False
        self.start_pulse = self.stop_pulse = self.reset_pulse = False
        self.last_start = 0
        self.motor, self.divert, self.state, self.track = 'STOP', 'B', 'STOPPED', '.' * (DIVERTER - SCANNER + 1)
        self.frame = self.output = ''
        self.failures = []
        self.fed = 0
        self.saw_hold = False

    def act(self, action):
        """Apply one operator or test-bench action before the next tick. Raises ValueError if impossible."""
        p = self.plant
        if action == 'start':
            self.start_pulse = True
        elif action == 'hold':
            self.hold_start = True
        elif action == 'release':
            self.hold_start = False
        elif action == 'stop':
            self.stop_pulse = True
        elif action == 'reset':
            self.reset_pulse = True
        elif action == 'jam':
            p.blocked = True
        elif action == 'clear':
            if not p.blocked:
                raise ValueError('There is no jam to clear.')
            return p.clear_jam()
        elif action in ('feedA', 'feedB'):
            box = p.feed(action[-1])
            if box is None:
                raise ValueError('The infeed is occupied; wait for the belt to move.')
            self.fed += 1
            return box
        elif action in ('unloadA', 'unloadB'):
            return p.unload(action[-1])
        else:
            raise ValueError('Unknown control.')
        return None

    def step(self):
        tick = self.tick + 1
        start = 1 if self.hold_start else int(self.start_pulse and not self.last_start and not self.reset_pulse)
        frame = self.plant.sensors() | dict(start=start, stop=int(self.stop_pulse), reset=int(self.reset_pulse))
        motor, divert, state, track = self.exchange(tick, frame)
        if start:
            self.start_pulse = False
        self.stop_pulse = self.reset_pulse = False
        self.last_start = start
        self.tick = tick
        self.frame = ' '.join(str(v) for v in (tick, *(frame[k] for k in FRAME_FIELDS)))
        self.output = f'{tick} {motor} {divert} {state} {track}'
        self.motor, self.divert, self.state, self.track = motor, divert, state, track
        self.saw_hold |= state == 'HOLDING'
        slipping = motor == 'RUN' and self.plant.stuck()
        exited = self.plant.run(divert) if motor == 'RUN' else None
        failures = self.monitor.check(tick, frame, motor, state, exited, self.plant, slipping)
        self.failures.extend(failures)
        return dict(tick=tick, frame=frame, motor=motor, divert=divert, state=state, track=track,
                    exited=None if exited is None else dict(id=exited[0]['id'], label=exited[0]['label'],
                                                             lane=exited[1]),
                    failures=failures, **self.plant.snapshot())


def all_sorted(bench, expected):
    sorted_count = bench.monitor.correct + bench.monitor.wrong
    if sorted_count != expected:
        return dict(tick=bench.tick, rule='goal', message=f'All {expected} boxes should reach a lane.',
                    expected=f'{expected} sorted', actual=f'{sorted_count} sorted')
    return None


# Each scenario is a script of operator/test-bench actions per tick plus a goal checked at the end.
SCENARIOS = {
    'sort': dict(
        title='Sort mixed boxes',
        story='Eight boxes, labels mixed and back to back. Each must land in its own lane.',
        ticks=22, prefill={},
        actions={1: ['start', 'feedA'], 2: ['feedB'], 3: ['feedB'], 5: ['feedA'], 6: ['feedA'], 7: ['feedB'],
                 9: ['feedB'], 10: ['feedA']},
        goal=lambda b: all_sorted(b, 8)),
    'jam': dict(
        title='Jam on the belt',
        story='A box gets stuck halfway. The controller must notice and stop the belt.',
        ticks=12, prefill={},
        actions={1: ['jam', 'start', 'feedA'], 2: ['feedB']},
        goal=lambda b: None if b.state == 'JAMMED' and b.motor == 'STOP' else dict(
            tick=b.tick, rule='goal', message='The controller should report JAMMED and keep the belt stopped.',
            expected='STOP JAMMED', actual=f'{b.motor} {b.state}')),
    'lane-full': dict(
        title='Lane A is full',
        story='Lane A is already full. An A box must wait at the diverter until lane A is emptied.',
        ticks=26, prefill={'A': ['A'] * LANE_CAPACITY},
        actions={1: ['start', 'feedB'], 2: ['feedA'], 3: ['feedB'], 16: ['unloadA']},
        goal=lambda b: all_sorted(b, 3) or (None if b.saw_hold else dict(
            tick=b.tick, rule='goal', message='The A box should have waited (HOLDING) while lane A was full.',
            expected='HOLDING seen', actual='never held'))),
    'stuck-start': dict(
        title='Stuck START after a jam',
        story='START is stuck on while the jam is cleared and RESET is pressed. The belt must not restart by itself.',
        ticks=30, prefill={},
        actions={1: ['jam', 'hold', 'feedA'], 2: ['feedB'], 8: ['clear'], 9: ['feedA'], 10: ['reset'],
                 14: ['release'], 16: ['start']},
        goal=lambda b: all_sorted(b, 1)),
    'stop': dict(
        title='STOP button',
        story='The operator presses STOP mid-run, then START again. The belt must obey both.',
        ticks=18, prefill={},
        actions={1: ['start', 'feedA'], 2: ['feedB'], 4: ['stop'], 8: ['start']},
        goal=lambda b: all_sorted(b, 2)),
}


def run_script(bench, scenario, on_tick=None):
    """Run one scenario on a fresh bench. Returns (trace, first_failure)."""
    trace = []
    for tick in range(1, scenario['ticks'] + 1):
        skipped = []
        for action in scenario['actions'].get(tick, []):
            try:
                bench.act(action)
            except ValueError:  # e.g. the infeed is still occupied because the belt never moved
                skipped.append(action)
        row = bench.step()
        row['actions'] = scenario['actions'].get(tick, [])
        row['skipped'] = skipped
        trace.append(row)
        if on_tick:
            on_tick(row)
    first = bench.failures[0] if bench.failures else scenario['goal'](bench)
    return trace, first
