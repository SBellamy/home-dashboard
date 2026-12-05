#!/usr/bin/env python3
"""Install a user-login startup unit; no system service or sudo required."""
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
units = Path.home() / '.config/systemd/user'
units.mkdir(parents=True, exist_ok=True)
unit = units / 'home-assistant-autostart.service'
content = f'''[Unit]
Description=Start the Home Assistant KVM VM
After=network.target

[Service]
Type=oneshot
ExecStart=/usr/bin/bash "{root}/scripts/start-haos.sh"
RemainAfterExit=yes

[Install]
WantedBy=default.target
'''
if unit.exists() and unit.read_text() != content:
    raise SystemExit(f'{unit} already exists with different content; inspect it first.')
unit.write_text(content)
subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
subprocess.run(['systemctl', '--user', 'enable', 'home-assistant-autostart.service'], check=True)
print('Home Assistant VM will start when you sign in to Linux Mint.')
