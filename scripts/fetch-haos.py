#!/usr/bin/env python3
"""Fetch the HAOS KVM image linked by the official installation docs."""
import hashlib
import json
import lzma
from pathlib import Path
import shutil
import urllib.request

VERSION = '18.4'
root = Path(__file__).resolve().parents[1] / 'data' / 'haos'
root.mkdir(parents=True, exist_ok=True)
name = f'haos_ova-{VERSION}.qcow2.xz'
request = urllib.request.Request(
    f'https://api.github.com/repos/home-assistant/operating-system/releases/tags/{VERSION}',
    headers={'User-Agent': 'home-dashboard-setup'})
with urllib.request.urlopen(request, timeout=30) as response:
    release = json.load(response)
asset = next(a for a in release['assets'] if a['name'] == name)
digest = asset.get('digest', '')
if not digest.startswith('sha256:'):
    raise SystemExit('No SHA-256 digest in the official release metadata. Verify manually before continuing.')
archive = root / name
if not archive.exists():
    part = archive.with_suffix('.partial')
    print(f'Downloading Home Assistant OS {VERSION} ({asset["size"]//1024//1024} MB)', flush=True)
    with urllib.request.urlopen(asset['browser_download_url'], timeout=60) as response, part.open('wb') as output:
        shutil.copyfileobj(response, output, 1024*1024)
    part.rename(archive)
with archive.open('rb') as handle:
    actual = hashlib.file_digest(handle, 'sha256').hexdigest()
if actual != digest.split(':', 1)[1]:
    raise SystemExit('Image checksum mismatch; do not boot this image.')
disk = root / 'homeassistant.qcow2'
if not disk.exists():
    print('Checksum verified. Extracting VM disk…', flush=True)
    part = disk.with_suffix('.partial')
    with lzma.open(archive, 'rb') as source, part.open('wb') as output:
        shutil.copyfileobj(source, output, 1024*1024)
    part.rename(disk)
(root / 'source.json').write_text(json.dumps({'version': VERSION, 'url': asset['browser_download_url'],
    'sha256': actual, 'size': asset['size']}, indent=2)+'\n')
print(f'Ready: {disk}', flush=True)
