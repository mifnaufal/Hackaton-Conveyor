# Conveyor Test Lab

Replay a software-in-the-loop conveyor test against a C controller. A Python plant model simulates one belt, one package, and two sensors. The controller makes every `RUN` / `STOP` decision; its output moves the simulated package, which changes the next sensor readings. `lab.py` runs the scenarios headless, `replay.html` only replays recorded traces, and `live.py` + `live.html` drive the controller interactively from a browser.

**Scope:** simulated control logic, not a safety-certified controller or a measurement of physical or hard real-time deadlines. The comparison uses a deliberately faulty build; don't deploy it on a machine.

## Quick start: development host

Requires Python 3.9+ and an x64 MSVC toolchain on Windows, or a C11 compiler (`cc`) on Linux. From the project directory:

```sh
python build.py
python -m unittest discover -s tests -v
python lab.py
python lab.py --variant bug
```

On Linux use `python3` if `python` is unavailable. The fixed build should pass normal, jam, and recovery (exit 0). The deliberately faulty build should fail recovery with unintended motion at tick 10 (exit 1). Missing, disconnected, malformed, or wrong-target controllers produce `INVALID` (exit 2).

Generate the offline visual replay from Git Bash or a Linux shell:

```sh
python lab.py --json > build/fixed.json
python lab.py --variant bug --json > build/bug.json  # exit 1 is expected
python make_demo.py build/fixed.json build/bug.json build/conveyor-demo.html
```

Open `build/conveyor-demo.html`, choose **Known bug → recovery**, and select **Jump to result**. The report marks the first failure. Switch to **Fixed** and step through ticks 10–13 to see the difference. No HTTP server is needed.

## Live operator console

Boot the QEMU guest (see below), then run `python live.py` from this directory and open `http://127.0.0.1:8765/`. The web console binds to loopback only. The launcher connects to the guest over SSH with strict host-key checking, checks that `uname -a` reports QNX 8.0.0, uploads `build/qnx/controller` to `/tmp`, and starts a fresh native control session. There is no automatic host fallback; `python live.py --host` is an explicit host-only test mode.

By default it uses the `qemu` preset: `root@127.0.0.1`, port `2240`, and `build/qnx-qemu/ssh/{lab_identity,known_hosts}`. Override with `--target vbox` (our earlier VirtualBox guest) or `--guest`, `--ssh-port`, `--ssh-dir` for another QNX 8.0 guest.

The page explains itself. It shows:

- the machine: belt, box, two photo-eyes with their beams, drive motor, and stack light;
- an operator panel: **START**, **Hold START**, **RESET**;
- test-bench faults: **Create jam**, **Clear jam**, **Load box**;
- the exact sensor frame and decision exchanged with QNX on every tick, with each field labelled;
- a guided scenario, a live safety check, and an event log.

Both builds are uploaded to the guest. Switch between **Fixed build** and **Known-bug build** on the page; each switch starts a fresh controller session. `--variant bug` selects the starting build.

Guided scenario, *stuck START after a jam*:

1. Click **Create jam**, then **Hold START**. Hold START keeps START asserted, like a stuck button or a PLC run signal that stays on.
2. Wait for `STOP JAMMED`. The box never reaches PE2, so the controller stops the belt after 6 ticks.
3. Click **Clear jam**, then **RESET** while START is still held.

Results:

- **Fixed build:** the belt stays at `STOP READY`. It runs again only after START is released and pressed again.
- **Known-bug build:** the controller answers `RUN RUNNING` on the RESET tick. The page flags **UNEXPECTED START-UP** and shows the exact frame, e.g. sent `11 0 0 1 1` → got `11 RUN RUNNING`.

The safety rule is: after RESET, the motor must not run until START goes from released to pressed again. This is the same rule as the `recovery` scenario in `lab.py`. Press Ctrl+C in the launcher terminal to stop the console.

## QNX 8.0 target verification

Verified on QNX 8.0.0 x86-64 under QEMU 11.1 with KVM (Kali Linux on WSL2, x86_64 host): the fixed build passed normal, jam, and recovery, and the known-bug build failed recovery at tick 10 (expected position 1, actual 2). The interactive console sequence below was also run against the same QEMU guest. Earlier runs on a VirtualBox guest produced identical JSON results.

Target: QNX SDP 8.0, `x86_64`, toolchain `qcc -Vgcc_ntox86_64`, guest image built with the SDP's `mkqnximage --type=qemu`. QEMU timings are not measurements of physical or real-time behaviour.

1. **SDP and controller build.** Install QNX SDP 8.0 with a noncommercial license from your myQNX account. Activate the environment (`source ~/qnx800/qnxsdp-env.sh` on Linux, or `qnxsdp-env.bat` in Command Prompt on Windows), check `qcc` is available, then run `python3 build.py --qnx`. This produces `build/qnx/controller` and `build/qnx/controller-bug`.
2. **Guest image.** In the same SDP shell, create a dedicated key and build the image in an empty folder:

   ```sh
   mkdir -p build/qnx-qemu/ssh build/qnx-qemu/image
   ssh-keygen -t ed25519 -N "" -f build/qnx-qemu/ssh/lab_identity
   cd build/qnx-qemu/image
   mkqnximage --type=qemu --arch=x86_64 --hostname=conveyor-qnx-qemu --ip=dhcp --ssh-ident=../ssh/lab_identity.pub
   cd ../../..
   ```

   Use forward slashes in `--ssh-ident`, even on Windows.
3. **Boot.** On a Linux x86_64 host with `qemu-system-x86_64` (Ubuntu, or WSL2), run `QNX_QEMU_HEADLESS=1 qemu/run-qnx-qemu.sh`. It uses KVM when `/dev/kvm` is writable (add yourself to the `kvm` group), otherwise TCG. QEMU user-mode networking forwards guest SSH to `127.0.0.1:2240` only. With WSL2's default localhost forwarding the port is also reachable from Windows. The serial console is logged to `build/qnx-qemu/image/output/qemu-console.log`.
4. **Pin the host key.** `mkqnximage` pre-generates the guest's host keys. Confirm that `ssh-keyscan -p 2240 -t ed25519 127.0.0.1` shows the same fingerprint as `ssh-keygen -lf build/qnx-qemu/image/local/misc_files/ssh_host_ed25519_key.pub`. Then write that public key into `build/qnx-qemu/ssh/known_hosts` as `[127.0.0.1]:2240 ssh-ed25519 AAAA...`.
5. **Run the tests.** Windows OpenSSH needs the explicit MAC and cipher shown below. Without them it fails with "Corrupted MAC on input". In Git Bash on Windows, first run `export MSYS_NO_PATHCONV=1`. Otherwise `/tmp/controller` is rewritten to a Windows path and the runner reports `INVALID`.

```sh
K=build/qnx-qemu/ssh
OPTS="-i $K/lab_identity -o IdentitiesOnly=yes -o UserKnownHostsFile=$K/known_hosts -o StrictHostKeyChecking=yes -o BatchMode=yes -o MACs=hmac-sha2-256-etm@openssh.com -c aes128-ctr"
ssh -T -p 2240 $OPTS root@127.0.0.1 uname -a
scp -O -P 2240 $OPTS build/qnx/controller build/qnx/controller-bug root@127.0.0.1:/tmp/
ssh -T -p 2240 $OPTS root@127.0.0.1 'chmod 700 /tmp/controller /tmp/controller-bug'
python3 lab.py --expect-platform qnx --json --command ssh -T -p 2240 $OPTS root@127.0.0.1 /tmp/controller > build/qnx-fixed.json
python3 lab.py --expect-platform qnx --variant bug --json --command ssh -T -p 2240 $OPTS root@127.0.0.1 /tmp/controller-bug > build/qnx-bug.json  # exit 1 is expected
python3 make_demo.py build/qnx-fixed.json build/qnx-bug.json build/qnx-demo.html
```

Then `python3 live.py` starts the live console against the same guest. For evidence, capture the QEMU guest, `uname -a`, and both test runs. The runner checks the controller's compile-time platform banner to catch accidental host runs; the banner alone does not authenticate a guest or prove its version.

## Wire protocol and scenarios

The runner starts a fresh controller process for each case, locally or via SSH without a PTY. The controller announces `CONVEYOR/1 <host|qnx> <fixed|bug>`. Each input line contains `tick inlet outlet start reset`; the four signals are `0` or `1`, and ticks start at 1 and increase by 1. Each output line is `tick <RUN|STOP> <STOPPED|RUNNING|JAMMED|READY>`.

- **Normal:** the package reaches the outlet and is delivered.
- **Jam:** a package enters but gets blocked before reaching the outlet; the controller stops at the six-tick simulated deadline.
- **Recovery:** remove the obstruction, place a package back on the belt, and reset while the old START signal is still held. The package must not move until START is released and asserted again. The known-bug build moves it at tick 10, on RESET.

## License

This project's source code is released under the [MIT License](LICENSE). It does not include and does not license the QNX SDP, QNX target images, or any VM images. Obtain those from QNX under their own terms and do not publish them with this project.
