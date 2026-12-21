#!/usr/bin/env python3
"""Copy Home Assistant backups out of the VM onto the Mini.

Downloads every backup HA holds that is not yet in the destination folder,
then keeps only the newest KEEP files there. Reads HA_URL / HA_TOKEN from the
repo's .env. Never prints the token.

    python3 scripts/pull-ha-backups.py [--dest DIR] [--keep N]
"""
import argparse, json, os, sys, tempfile, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEST = Path.home() / 'Backups' / 'home-assistant'

def load_env():
    env = {}
    path = ROOT / '.env'
    for line in path.read_text().splitlines() if path.exists() else []:
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            env[key.strip()] = value.strip().strip('"\'')
    env.update({k: v for k, v in os.environ.items() if k in ('HA_URL', 'HA_TOKEN')})
    return env

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dest', type=Path, default=DEFAULT_DEST)
    ap.add_argument('--keep', type=int, default=14)
    args = ap.parse_args()
    env = load_env()
    if not env.get('HA_TOKEN'):
        raise SystemExit('Set HA_TOKEN in the private .env file first.')
    base = env.get('HA_URL', 'http://homeassistant.local:8123').rstrip('/')
    headers = {'Authorization': f"Bearer {env['HA_TOKEN']}"}

    # The REST API has no backup list, so use the websocket API.
    import asyncio, websockets
    async def backups():
        async with websockets.connect(base.replace('http', 'ws', 1) + '/api/websocket', max_size=None) as ws:
            await ws.recv()
            await ws.send(json.dumps({'type': 'auth', 'access_token': env['HA_TOKEN']}))
            if json.loads(await ws.recv()).get('type') != 'auth_ok':
                raise SystemExit('Home Assistant rejected the token.')
            await ws.send(json.dumps({'id': 1, 'type': 'backup/info'}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get('id') == 1:
                    return msg['result']['backups']
    found = asyncio.run(backups())

    args.dest.mkdir(parents=True, exist_ok=True)
    os.chmod(args.dest, 0o700)
    copied = 0
    for b in found:
        if 'hassio.local' not in b.get('agents', {}):
            continue
        name = f"{b['date'][:19].replace(':', '-')}_{b['backup_id']}.tar"
        target = args.dest / name
        if target.exists():
            continue
        url = f"{base}/api/backup/download/{b['backup_id']}?agent_id=hassio.local"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=600) as r, \
                tempfile.NamedTemporaryFile(dir=args.dest, delete=False) as tmp:
            while chunk := r.read(1 << 20):
                tmp.write(chunk)
        os.chmod(tmp.name, 0o600)
        os.replace(tmp.name, target)
        copied += 1
        print(f'Copied {name} ({target.stat().st_size / 1e6:.1f} MB)')

    kept = sorted(args.dest.glob('*.tar'))
    for old in kept[:-args.keep] if args.keep > 0 else []:
        old.unlink()
        print(f'Removed old copy {old.name}')
    print(f'{copied} new, {min(len(kept), args.keep)} kept in {args.dest}')

if __name__ == '__main__':
    main()
