#!/usr/bin/env bash
# Boot the QNX 8.0 x86_64 image built by `mkqnximage --type=qemu` under QEMU,
# with user-mode networking and the guest's SSH port forwarded to host loopback only.
#
# Usage: qemu/run-qnx-qemu.sh [IMAGE_DIR] [SSH_PORT]
#   IMAGE_DIR  mkqnximage directory (default: build/qnx-qemu/image)
#   SSH_PORT   host loopback port forwarded to guest :22 (default: 2240)
#   QNX_QEMU_HEADLESS=1  run detached, serial console in output/qemu-console.log
#
# Uses KVM when /dev/kvm is writable, otherwise falls back to TCG (functional
# testing only; do not use TCG timings for performance claims).
set -euo pipefail

repo_dir="$(cd "$(dirname "$0")/.." && pwd)"
image_dir="${1:-$repo_dir/build/qnx-qemu/image}"
ssh_port="${2:-${QNX_SSH_PORT:-2240}}"
out="$image_dir/output"

for f in "$out/ifs.bin" "$out/disk-qemu.vmdk"; do
    [ -e "$f" ] || { echo "missing $f (build the image with mkqnximage --type=qemu first)" >&2; exit 2; }
done
command -v qemu-system-x86_64 >/dev/null || { echo "qemu-system-x86_64 not found in PATH" >&2; exit 2; }

if [ -w /dev/kvm ]; then
    accel=(-enable-kvm -cpu host)
    echo "accel: kvm"
else
    accel=(-accel tcg -cpu max)
    echo "accel: tcg (no write access to /dev/kvm)"
fi

mac="52:54:00:12:34:56"
if [ -f "$out/options" ]; then
    m="$(sed -n "s/^OPT_MACADDR='\(.*\)'/\1/p" "$out/options")"
    [ -n "$m" ] && mac="$m"
fi

if [ "${QNX_QEMU_HEADLESS:-0}" = 1 ]; then
    # Serial console goes to a log file; QEMU detaches into the background.
    console=(-display none -serial file:"$out/qemu-console.log" -daemonize)
else
    console=(-nographic -serial mon:stdio)
fi

echo "guest ssh: 127.0.0.1:$ssh_port -> guest:22"
exec qemu-system-x86_64 \
    -smp 2 "${accel[@]}" -m 1G \
    -drive file="$out/disk-qemu.vmdk",if=ide,id=drv0 \
    -netdev user,id=net0,hostfwd=tcp:127.0.0.1:"$ssh_port"-:22 \
    -device virtio-net-pci,netdev=net0,mac="$mac" \
    -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 \
    -kernel "$out/ifs.bin" \
    -pidfile "$out/qemu.pid" \
    "${console[@]}"
