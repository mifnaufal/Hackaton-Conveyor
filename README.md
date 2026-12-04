# Sorting Line Test Lab

Test a QNX conveyor controller before the conveyor exists. A Python model of an A/B sorting line feeds the C controller one sensor frame per tick. The controller decides whether the belt runs and which lane the diverter picks; that decision moves the simulated boxes, which changes the next sensor frame. A rules monitor checks every tick from the outside, like an inspector standing next to the machine.

- `lab.py` runs five scripted tests headless and gives PASS / FAIL / INVALID with the exact tick and rule.
- `live.py` + `live.html` show the machine in a browser. You can drive it yourself or watch the same five tests run against the controller on QNX.
- `make_demo.py` + `replay.html` bundle recorded runs into one offline page.

[![Sorting Line Test Lab demo video](docs/img/video-poster.jpg)](https://youtu.be/ht-WO6ptBCg)

**Demo video (2:18):** [watch on YouTube](https://youtu.be/ht-WO6ptBCg), or the [720p copy in this repo](docs/demo-video-720p.mp4).

**Hackathon category:** Developer Tooling & Host Tools. The whole project was written during the QNX Global Hackathon submission period (first commit 2 December 2026).

**Scope:** simulated control logic. It does not measure physical timing, validate hard real-time deadlines, or certify machine safety. The two bug builds exist only to show what the tests catch; don't deploy them on a machine.

## Screenshots

Live console in the browser, driving the controller on the QNX 8.0 guest. The badge at the top right shows `uname -a` from the guest.

![Live console overview](docs/img/01-hero-overview.jpg)

| The correct controller sorting | Sort bug: a box in the wrong lane |
|---|---|
| ![Correct sorting](docs/img/02-correct-sorting-running.jpg) | ![Sort bug](docs/img/04-sort-bug-wrong-lane.jpg) |
| **Restart bug: belt starts by itself after RESET** | **Automatic tests with a plain-language explanation** |
| ![Restart bug](docs/img/06-restart-bug-unexpected-start.jpg) | ![Automatic tests](docs/img/08-automatic-tests-and-explanation.jpg) |

Test report: every test against every build.

![Test report matrix](docs/img/09-test-report-matrix.jpg)

`lab.py` against the three builds running on QNX 8.0 under QEMU:

![lab.py runs on QNX](docs/img/11-terminal-qnx-lab-runs.jpg)

Offline replay, jumped to the first broken rule (tick 10):

![Replay at tick 10](docs/img/13-replay-failure-tick-10.jpg)

### Recordings

| Correct controller | Sort bug | Restart bug |
|---|---|---|
| ![Correct controller](docs/img/demo-correct.gif) | ![Sort bug](docs/img/demo-sort-bug.gif) | ![Restart bug](docs/img/demo-restart-bug.gif) |

## The machine

```
 INFEED   ·   SCANNER   ·   JAM?   ·   DIVERTER ──► lane B
 cell 0   1   cell 2    3   cell 4  5  cell 6
                                          └──► lane A (down)
```

Boxes labelled **A** or **B** enter at cell 0. Each tick the belt runs, every box moves one cell. The scanner at cell 2 reads the label; the controller has to remember where each box is (a shift register) because the diverter at cell 6 cannot read labels. Each lane holds 4 boxes. The controller sees only its sensors: box at scanner + label, box at diverter, lane A/B full, and the START, STOP, RESET buttons.

Controller states: `STOPPED`, `RUNNING`, `HOLDING` (box waiting because its lane is full), `JAMMED` (the box it expected at the diverter never arrived), `READY` (after RESET, waiting for START).

### Rules checked on every tick

| Rule | Meaning |
|---|---|
| `stop` | STOP must stop the belt at once. |
| `unexpected-start` | After STOP or RESET, the belt stays stopped until START is pressed again. |
| `wrong-lane` | Every box ends up in the lane printed on it. |
| `overflow` | A full lane never receives another box. |
| `jam-not-stopped` | A jammed belt is stopped within 3 ticks. |

### Scripted tests

| Test | Situation |
|---|---|
| `sort` | Eight mixed boxes, back to back. Each must land in its own lane. |
| `jam` | A box gets stuck halfway. The controller must notice and stop. |
| `lane-full` | Lane A is full. The next A box waits (`HOLDING`) until lane A is emptied. |
| `stuck-start` | START is stuck on while a jam is cleared and RESET pressed. The belt must not restart by itself. |
| `stop` | STOP is pressed mid-run, then START again. |

### Three controller builds

| Build | What it does | Caught by |
|---|---|---|
| `fixed` | The correct controller. | passes all 5 |
| `restart-bug` | Restarts on RESET if START is still held. | `stuck-start`, tick 10 |
| `sort-bug` | Off by one: routes each box by the label of the box behind it. | `sort`, `lane-full`, `stuck-start`, `stop` (wrong lane) |

## Quick start: development host

Requires Python 3.9+ and an x64 MSVC toolchain on Windows, or a C11 compiler (`cc`) on Linux.

```sh
python build.py
python -m unittest discover -s tests -v
python lab.py
python lab.py --variant restart-bug
python lab.py --variant sort-bug
```

Exit codes: 0 all PASS, 1 a rule broke (expected for the bug builds), 2 `INVALID` (missing, disconnected, malformed, or wrong-target controller). An `INVALID` run is never counted as a pass.

Live console in host-only mode: `python live.py --host`, then open `http://127.0.0.1:8765/`.

Offline replay (Git Bash or Linux shell):

```sh
python lab.py --json > build/fixed.json
python lab.py --variant restart-bug --json > build/restart-bug.json   # exit 1 is expected
python lab.py --variant sort-bug --json > build/sort-bug.json         # exit 1 is expected
python make_demo.py build/fixed.json build/restart-bug.json build/sort-bug.json build/replay.html
```

Open `build/replay.html`. The table shows every test against every build; click a cell to watch that run tick by tick, and **Jump to tick N** goes to the first broken rule. No server is needed.

## Live console

Boot the QEMU guest (below), run `python live.py`, and open `http://127.0.0.1:8765/`. The server binds to loopback only and rejects cross-origin control requests. The launcher connects over SSH with strict host-key checking, checks that `uname -a` reports QNX 8.0.0, uploads all three builds to `/tmp/conveyor-live/`, and starts a fresh controller session for each build or test. There is no silent host fallback.

The page:

1. **Pick the controller**: correct, sort bug, or restart bug.
2. **Watch it work**: the belt, scanner, jam, diverter, both lanes, the stack light, and the controller's memory of where it thinks each box is (shown red where it is wrong). A plain-language status line and a scoreboard count correct and wrong boxes and broken rules.
   - **Run an automatic test** plays one of the five tests, or all five, and explains any failure.
   - **Or drive it yourself**: START, STOP, RESET, START stuck on, add A/B boxes, auto feed, create or clear a jam, empty a lane.
3. **Test report**: the same table as `lab.py`, filled as you run tests.

The **Engineer view** shows the exact frames exchanged with QNX, the rules, and an event log.

By default it uses the `qemu` preset: `root@127.0.0.1`, port `2240`, and `build/qnx-qemu/ssh/{lab_identity,known_hosts}`. Override with `--target vbox` or `--guest`, `--ssh-port`, `--ssh-dir` for another QNX 8.0 guest. Press Ctrl+C to stop.

## How it uses QNX

| Where | What happens on QNX 8.0 |
|---|---|
| `controller/controller.c` | The controller under test. Built with `qcc -Vgcc_ntox86_64`; `#ifdef __QNXNTO__` sets the banner to `CONVEYOR/2 qnx <build>`, so a host build can never pass as a QNX run. |
| `build.py --qnx` | Cross-compiles all three builds with the QNX SDP 8.0 toolchain into `build/qnx/`. |
| `qemu/run-qnx-qemu.sh` | Boots the QNX 8.0 x86-64 guest made by `mkqnximage --type=qemu`, with SSH forwarded to `127.0.0.1:2240`. |
| `lab.py --expect-platform qnx --command ...` | Runs every test against the controller process on the QNX guest over SSH. It marks the run `INVALID` unless the banner says `qnx`. |
| `live.py` | Checks `uname -a` reports QNX 8.0.0, uploads the builds to `/tmp/conveyor-live/` on the guest, and drives the live console from the real QNX process. |

Output: one PASS / FAIL / INVALID line per test, with the tick and rule that broke (see [QNX 8.0 target verification](#qnx-80-target-verification) for the results).

## QNX 8.0 target verification

Verified on QNX 8.0.0 x86-64 under QEMU 11.1 with KVM (Kali Linux on WSL2): `fixed` passed all five tests; `restart-bug` failed only `stuck-start` at tick 10 (`unexpected-start`); `sort-bug` failed `sort` and `lane-full` at tick 7, `stuck-start` at tick 22, and `stop` at tick 11 (all `wrong-lane`), and passed `jam`. The QNX traces were identical, tick for tick, to the host runs, and the live console gave the same table against the same guest.

Target: QNX SDP 8.0, `x86_64`, toolchain `qcc -Vgcc_ntox86_64`, guest image from the SDP's `mkqnximage --type=qemu`. QEMU timings are not measurements of physical or real-time behaviour.

1. **SDP and controller build.** Install QNX SDP 8.0 with a noncommercial license from your myQNX account. Activate the environment (`source ~/qnx800/qnxsdp-env.sh` on Linux, or `qnxsdp-env.bat` in Command Prompt on Windows), check `qcc` is available, then run `python3 build.py --qnx`. This produces `build/qnx/controller`, `controller-restart-bug`, and `controller-sort-bug`.
2. **Guest image.** In the same SDP shell, create a dedicated key and build the image in an empty folder:

   ```sh
   mkdir -p build/qnx-qemu/ssh build/qnx-qemu/image
   ssh-keygen -t ed25519 -N "" -f build/qnx-qemu/ssh/lab_identity
   cd build/qnx-qemu/image
   mkqnximage --type=qemu --arch=x86_64 --hostname=conveyor-qnx-qemu --ip=dhcp --ssh-ident=../ssh/lab_identity.pub
   cd ../../..
   ```

   Use forward slashes in `--ssh-ident`, even on Windows.
3. **Boot.** On a Linux x86_64 host with `qemu-system-x86_64` (Ubuntu, or WSL2), run `QNX_QEMU_HEADLESS=1 qemu/run-qnx-qemu.sh`. It uses KVM when `/dev/kvm` is writable (add yourself to the `kvm` group), otherwise TCG. QEMU user-mode networking forwards guest SSH to `127.0.0.1:2240` only; with WSL2's default localhost forwarding it is reachable from Windows too. The serial console is logged to `build/qnx-qemu/image/output/qemu-console.log`.
4. **Pin the host key.** `mkqnximage` pre-generates the guest's host keys. Confirm that `ssh-keyscan -p 2240 -t ed25519 127.0.0.1` shows the same fingerprint as `ssh-keygen -lf build/qnx-qemu/image/local/misc_files/ssh_host_ed25519_key.pub`, then write that key into `build/qnx-qemu/ssh/known_hosts` as `[127.0.0.1]:2240 ssh-ed25519 AAAA...`.
5. **Run the tests.** Windows OpenSSH needs the explicit MAC and cipher below, or it fails with "Corrupted MAC on input". In Git Bash on Windows, first run `export MSYS_NO_PATHCONV=1`, or `/tmp/...` is rewritten to a Windows path and the runner reports `INVALID`.

```sh
K=build/qnx-qemu/ssh
OPTS="-i $K/lab_identity -o IdentitiesOnly=yes -o UserKnownHostsFile=$K/known_hosts -o StrictHostKeyChecking=yes -o BatchMode=yes -o MACs=hmac-sha2-256-etm@openssh.com -c aes128-ctr"
SSH="ssh -T -p 2240 $OPTS root@127.0.0.1"
$SSH uname -a
$SSH 'mkdir -p /tmp/conveyor-live'
scp -O -P 2240 $OPTS build/qnx/controller build/qnx/controller-restart-bug build/qnx/controller-sort-bug root@127.0.0.1:/tmp/conveyor-live/
$SSH 'chmod 700 /tmp/conveyor-live/*'
for v in fixed restart-bug sort-bug; do
  bin=/tmp/conveyor-live/controller; [ $v = fixed ] || bin=$bin-$v
  python3 lab.py --expect-platform qnx --variant $v --json --command $SSH $bin > build/qnx-$v.json
done
python3 make_demo.py build/qnx-fixed.json build/qnx-restart-bug.json build/qnx-sort-bug.json build/qnx-replay.html
```

The runner checks the controller's compile-time banner (`CONVEYOR/2 qnx <build>`) to catch accidental host runs; the banner alone does not authenticate a guest or prove its version, so keep `uname -a` with your evidence.

## Wire protocol

The runner starts a fresh controller process per test, locally or via SSH without a PTY. The controller first prints `CONVEYOR/2 <host|qnx> <fixed|restart-bug|sort-bug>`. Then, per tick:

- **in:** `tick scan label pe_div full_a full_b start stop reset`. All signals are `0` or `1`; `label` is 0 for A and 1 for B; ticks start at 1 and increase by 1.
- **out:** `tick <RUN|STOP> <A|B> <STATE> <track>`. `A|B` is the diverter position. `track` is five characters for cells 2 to 6, each `A`, `B`, or `.`: where the controller believes the boxes are.

Any other line, a wrong tick, a missing answer, or an extra byte makes the run `INVALID`.

## License

This project's source code is released under the [MIT License](LICENSE). It does not include and does not license the QNX SDP, QNX target images, or any VM images. Obtain those from QNX under their own terms and do not publish them with this project.
