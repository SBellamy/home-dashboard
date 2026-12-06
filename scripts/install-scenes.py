#!/usr/bin/env python3
"""Install persistent HA scenes via its editor API, without activating lights.

Existing scene IDs are left untouched so edits made in Home Assistant survive.
"""
import json
import os
from pathlib import Path
import sys
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.main import HA_URL, HA_TOKEN, summarize_lights
from app.scenes import SCENES, scene_config

if not HA_TOKEN:
    raise SystemExit('Set HA_TOKEN in the private .env file first.')
with httpx.Client(base_url=HA_URL, timeout=20, trust_env=False,
                  headers={'Authorization': f'Bearer {HA_TOKEN}'}) as client:
    response = client.get('/api/states')
    response.raise_for_status()
    lights = summarize_lights(response.json())
    if not lights:
        raise SystemExit('No lights found. No scenes written.')
    # Record the intended targets locally before mutating any scene configuration.
    path = Path(__file__).resolve().parents[1] / 'data/scene-install.json'
    path.write_text(json.dumps({'targets': [l['entity_id'] for l in lights],
                               'scene_ids': [s['config_id'] for s in SCENES]}, indent=2)+'\n')
    path.chmod(0o600)
    for preset in SCENES:
        url = '/api/config/scene/config/' + preset['config_id']
        existing = client.get(url)
        if existing.status_code == 200:
            print(f'Kept existing: {preset["name"]}', flush=True)
            continue
        if existing.status_code != 404:
            raise SystemExit(f'Could not inspect scene {preset["name"]}: HTTP {existing.status_code}')
        saved = client.post(url, json=scene_config(preset, lights))
        if saved.status_code != 200:
            raise SystemExit(f'Could not save scene {preset["name"]}: HTTP {saved.status_code}')
        print(f'Saved in Home Assistant: {preset["name"]}', flush=True)
print('Scene library installed. No lights were changed.')
