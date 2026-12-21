#!/usr/bin/env bash
# Start the Home Assistant VM through its user unit (installed by
# scripts/install-autostart.py). Stop it with: systemctl --user stop home-assistant-vm
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -e "$HOME/.config/systemd/user/home-assistant-vm.service" ]] || {
  echo 'Run python3 scripts/install-autostart.py first.'; exit 1; }
if systemctl --user is-active --quiet home-assistant-vm.service; then
  echo 'Home Assistant VM is already running.'
  exit 0
fi
systemctl --user start home-assistant-vm.service
echo 'Home Assistant VM starting: 2 vCPUs, 3 GB RAM. Logs: journalctl --user -u home-assistant-vm'
