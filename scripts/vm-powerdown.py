#!/usr/bin/env python3
"""Request a clean ACPI shutdown; never force-stop the VM."""
import json
from pathlib import Path
import socket

path = Path(__file__).resolve().parents[1] / 'data/haos/control.sock'
with socket.socket(socket.AF_UNIX) as connection:
    connection.settimeout(5)
    connection.connect(str(path))
    stream = connection.makefile('rwb', buffering=0)
    json.loads(stream.readline())
    for command in ['qmp_capabilities', 'system_powerdown']:
        stream.write((json.dumps({'execute': command})+'\n').encode())
        while True:
            reply = json.loads(stream.readline())
            if 'error' in reply:
                raise SystemExit(reply['error'])
            if 'return' in reply:
                break
print('Requested clean Home Assistant shutdown.')
