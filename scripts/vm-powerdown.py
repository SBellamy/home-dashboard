#!/usr/bin/env python3
"""Shut the Home Assistant VM down cleanly; never force-stop it.

Asks the HA Supervisor to power off the host (HAOS ignores the ACPI power
button), falling back to an ACPI request if HA can't be reached.

    vm-powerdown.py            request shutdown and return
    vm-powerdown.py --wait PID ...then wait (up to --timeout s) for PID to exit;
                               used as the home-assistant-vm unit's ExecStop
"""
import argparse, json, os, socket, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def load_env():
    env = {}
    path = ROOT / '.env'
    for line in path.read_text().splitlines() if path.exists() else []:
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            env[key.strip()] = value.strip().strip('"\'')
    return env

def supervisor_shutdown():
    """POST /host/shutdown through HA's websocket supervisor/api. Returns True if accepted."""
    env = load_env()
    if not env.get('HA_TOKEN'):
        return False
    try:
        import asyncio, websockets
    except ImportError:
        return False
    url = env.get('HA_URL', 'http://homeassistant.local:8123').rstrip('/').replace('http', 'ws', 1) + '/api/websocket'
    async def run():
        async with websockets.connect(url, open_timeout=5) as ws:
            await ws.recv()
            await ws.send(json.dumps({'type': 'auth', 'access_token': env['HA_TOKEN']}))
            if json.loads(await ws.recv()).get('type') != 'auth_ok':
                return False
            await ws.send(json.dumps({'id': 1, 'type': 'supervisor/api', 'endpoint': '/host/shutdown',
                                      'method': 'post', 'timeout': None}))
            try:
                while True:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 15))
                    if msg.get('id') == 1:
                        return msg.get('success', False)
            except (asyncio.TimeoutError, websockets.ConnectionClosed):
                return True  # HA went away mid-call: shutdown is under way
    try:
        return asyncio.run(run())
    except (OSError, asyncio.TimeoutError, websockets.WebSocketException):
        return False

def acpi_powerdown():
    path = ROOT / 'data/haos/control.sock'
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

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wait', metavar='PID', nargs='?', const='', default=None)
    ap.add_argument('--timeout', type=int, default=110)
    args = ap.parse_args()
    if not (ROOT / 'data/haos/control.sock').exists():
        print('Home Assistant VM is not running.')
        return
    if supervisor_shutdown():
        print('Asked the Home Assistant Supervisor to shut down.', flush=True)
    else:
        try:
            acpi_powerdown()
        except (FileNotFoundError, ConnectionRefusedError):
            print('Home Assistant VM is not running.')
            return
        print('Home Assistant unreachable; sent ACPI power button instead.', flush=True)
    if args.wait:
        pid = int(args.wait)
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                print('Home Assistant VM has shut down.')
                return
            time.sleep(1)
        print(f'VM still running after {args.timeout}s; systemd will stop it.')

if __name__ == '__main__':
    main()
