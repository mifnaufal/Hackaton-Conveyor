# Conveyor Test Lab

Replay a software-in-the-loop conveyor test against a C controller. A Python plant model simulates one belt, one package, and two sensors. The controller makes every `RUN` / `STOP` decision; its output moves the simulated package, which changes the next sensor readings. The browser only replays recorded traces.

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

## QNX 8.0 / QEMU verification (not yet performed)

1. Obtain and activate the noncommercial SDP 8.0 license through your myQNX account. Use the official [Quick Start Target Image for QEMU guide](https://www.qnx.com/developers/docs/qnxeverywhere/com.qnx.doc.target_images/topic/qsti_qemu/about.html) to set up the x86-64 guest on supported Ubuntu.
2. Activate the SDP environment in your build shell (e.g. `source ~/qnx800/qnxsdp-env.sh` on Linux, or run the installed `qnxsdp-env.bat` in Command Prompt on Windows). Check `qcc` is available, then run `python3 build.py --qnx` (or `python build.py --qnx` on Windows). The target is `gcc_ntox86_64`.
3. Enable or configure SSH on the guest as appropriate. Set `QNX_GUEST` to the verified `user@host` in your shell. The examples assume the default SSH port; for a forwarded port use `scp -P PORT` and `ssh -p PORT`. Use a trusted private network or locally forwarded port. Verify the host key against your VM before accepting it; configure working key authentication and existing host-key trust before using batch mode.

```sh
ssh "$QNX_GUEST" uname -a
scp build/qnx/controller build/qnx/controller-bug "$QNX_GUEST":/tmp/
ssh "$QNX_GUEST" 'chmod 700 /tmp/controller /tmp/controller-bug'
python3 lab.py --expect-platform qnx --json --command ssh -T -o BatchMode=yes "$QNX_GUEST" /tmp/controller > build/qnx-fixed.json
python3 lab.py --expect-platform qnx --variant bug --json --command ssh -T -o BatchMode=yes "$QNX_GUEST" /tmp/controller-bug > build/qnx-bug.json
python3 make_demo.py build/qnx-fixed.json build/qnx-bug.json build/qnx-demo.html
```

For evidence, capture the QEMU guest, `uname -a`, and both test runs. The runner checks the controller's compile-time platform banner to catch accidental host runs; the banner alone does not authenticate a guest or prove its version.

## Wire protocol and scenarios

The runner starts a fresh controller process for each case, locally or via SSH without a PTY. The controller announces `CONVEYOR/1 <host|qnx> <fixed|bug>`. Each input line contains `tick inlet outlet start reset`; the four signals are `0` or `1`, and ticks start at 1 and increase by 1. Each output line is `tick <RUN|STOP> <STOPPED|RUNNING|JAMMED|READY>`.

- **Normal:** the package reaches the outlet and is delivered.
- **Jam:** a package enters but gets blocked before reaching the outlet; the controller stops at the six-tick simulated deadline.
- **Recovery:** remove the obstruction, place a package back on the belt, and reset while the old START signal is still held. The package must not move until START is released and asserted again. The known-bug build moves it at tick 10, on RESET.

Submission is not ready until native QNX/QEMU runs are recorded, the project license and public repository are in place, and a demo video is prepared. Do not publish the proprietary QNX SDK or VM images with the project.
