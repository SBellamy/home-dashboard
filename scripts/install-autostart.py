#!/usr/bin/env python3
"""Install the user units that run Home Assistant and copy its backups off the VM.

- home-assistant-vm.service: runs the VM; stopping it asks the guest to shut
  down cleanly (ACPI) and waits for it instead of killing QEMU.
- home-assistant-backup-pull.timer: daily copy of HA backups to ~/Backups.

For the VM to start at boot without a login, and to get time for a clean
shutdown when the Mini powers off, two one-time root steps are printed at the end.
"""
from pathlib import Path
import os, subprocess

root = Path(__file__).resolve().parents[1]
units = Path.home() / '.config/systemd/user'
units.mkdir(parents=True, exist_ok=True)

files = {
    'home-assistant-vm.service': f'''[Unit]
Description=Home Assistant OS VM (KVM)
# Keep retrying at boot until NetworkManager has created tap-ha.
StartLimitIntervalSec=0

[Service]
Type=simple
WorkingDirectory={root}
ExecStart=/usr/bin/bash "{root}/scripts/run-haos-vm.sh"
ExecStop=/usr/bin/python3 "{root}/scripts/vm-powerdown.py" --wait $MAINPID
TimeoutStopSec=120
Restart=on-failure
RestartSec=15

[Install]
WantedBy=default.target
''',
    'home-assistant-backup-pull.service': f'''[Unit]
Description=Copy Home Assistant backups from the VM to ~/Backups/home-assistant

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 "{root}/scripts/pull-ha-backups.py"
''',
    'home-assistant-backup-pull.timer': '''[Unit]
Description=Daily copy of Home Assistant backups (HA backs up at 04:30)

[Timer]
OnCalendar=*-*-* 05:15
Persistent=true
RandomizedDelaySec=5min

[Install]
WantedBy=timers.target
''',
}
for name, content in files.items():
    (units / name).write_text(content)

# The previous login-triggered oneshot is replaced by home-assistant-vm.service.
legacy = units / 'home-assistant-autostart.service'
if legacy.exists():
    subprocess.run(['systemctl', '--user', 'disable', legacy.name], check=False)
    legacy.unlink()

subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
subprocess.run(['systemctl', '--user', 'enable', 'home-assistant-vm.service',
                'home-assistant-backup-pull.timer'], check=True)
subprocess.run(['systemctl', '--user', 'start', 'home-assistant-backup-pull.timer'], check=True)

user, uid = os.environ.get('USER', 'tom'), os.getuid()
print(f'''Installed. One-time root steps (skip any already done):
  sudo loginctl enable-linger {user}
  sudo mkdir -p /etc/systemd/system/user@{uid}.service.d
  printf '[Unit]\\nAfter=network-online.target NetworkManager.service avahi-daemon.service\\n[Service]\\nTimeoutStopSec=150\\n' | sudo tee /etc/systemd/system/user@{uid}.service.d/zz-homeassistant-vm.conf
  sudo systemctl daemon-reload
Linger starts the VM at boot without a login. The drop-in stops your user session
(and the VM) before networking at shutdown, so the Supervisor is still reachable,
and replaces Ubuntu's 5 s user-session stop timeout so the VM can shut down cleanly.
Keep the zz- prefix: it must sort after Ubuntu's timeout.conf. Also set HA_URL in
.env to HA's reserved IP: the .local name may not resolve late in a shutdown.''')
