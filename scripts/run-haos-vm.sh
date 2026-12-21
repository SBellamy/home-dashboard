#!/usr/bin/env bash
# Runs the Home Assistant OS VM in the foreground. Started by the
# home-assistant-vm.service user unit (see scripts/install-autostart.py);
# use `systemctl --user start|stop home-assistant-vm` rather than running this directly.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
[[ -r /dev/kvm && -w /dev/kvm ]] || { echo 'KVM access required.'; exit 1; }
[[ -e data/network/confirmed ]] || { echo 'Run scripts/prepare-network.sh first.'; exit 1; }
[[ -e data/haos/homeassistant.qcow2 ]] || { echo 'Run python3 scripts/fetch-haos.py first.'; exit 1; }
# At boot the user manager can start before NetworkManager creates tap-ha.
for attempt in {1..60}; do
  [[ -e /sys/class/net/tap-ha ]] && break
  sleep 1
done
[[ -e /sys/class/net/tap-ha ]] || { echo 'VM network interface tap-ha is unavailable.'; exit 1; }
[[ -e data/haos/OVMF_VARS.fd ]] || cp /usr/share/OVMF/OVMF_VARS_4M.fd data/haos/OVMF_VARS.fd
exec /usr/bin/qemu-system-x86_64 -name homeassistant -machine q35,accel=kvm -cpu host -smp 2 -m 3072 \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive "if=pflash,format=raw,file=$PWD/data/haos/OVMF_VARS.fd" \
  -drive "file=$PWD/data/haos/homeassistant.qcow2,format=qcow2,if=virtio" \
  -netdev tap,id=lan,ifname=tap-ha,script=no,downscript=no \
  -device virtio-net-pci,netdev=lan,mac=52:54:00:a9:18:04 \
  -display none -chardev "socket,id=console,path=$PWD/data/haos/console.sock,server=on,wait=off,logfile=$PWD/data/haos/serial.log,logappend=on" \
  -serial chardev:console \
  -qmp "unix:$PWD/data/haos/control.sock,server=on,wait=off"
