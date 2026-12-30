import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from app import main, metrics

ROOT = Path(__file__).resolve().parents[1]


def light(entity_id, state, **extra):
    return {'entity_id': f'light.{entity_id}', 'name': entity_id.title(), 'state': state, 'brightness': None,
            'rgb_color': None, 'color_temp_kelvin': None} | extra


def snapshot(**changes):
    return {
        'updated_at': datetime.now(timezone.utc).isoformat(), 'collection_seconds': 0.4,
        'checks': {'gateway': {'ok': True, 'retrying': True, 'latency_ms': None, 'detail': 'Timed out, retrying (1/3)'},
                   'internet': {'ok': True, 'latency_ms': 70, 'detail': 'Responding'}},
        'devices': [{'id': 'bulb.local', 'name': 'Lamp', 'role': 'light', 'discovered': False},
                    {'id': 'server.local', 'name': 'Matter Server', 'role': 'matter-server', 'discovered': True}],
        'homeassistant': {
            'connected': True, 'response_seconds': 0.05,
            'lights': [light('white', 'on', brightness=255, rgb_color=[255, 238, 223], color_temp_kelvin=5524),
                       light('blue', 'on', brightness=51, rgb_color=[0, 0, 255]),
                       light('dark', 'off'), light('gone', 'unavailable')],
            'scenes': [{'key': 'cozy', 'name': 'Cozy', 'available': True, 'last_activated': '2026-12-30T00:00:00+00:00'},
                       {'key': 'party', 'name': 'Party', 'available': True, 'last_activated': None},
                       {'key': 'red', 'name': 'Red', 'available': False, 'last_activated': None}],
            'players': [{'entity_id': 'media_player.den', 'name': 'Den', 'state': 'buffering', 'volume_pct': None,
                         'title': 'Private song'}]},
    } | changes


def read(page):
    """{'name{labels}': value} for every sample on the page."""
    return {k: float(v) for k, v in (line.rsplit(' ', 1) for line in page.decode().splitlines()
                                     if line and not line.startswith('#'))}


def find(samples, metric, /, **labels):
    found = [v for k, v in samples.items() if k.split('{')[0] == metric
             and all(f'{key}="{value}"' in k for key, value in labels.items())]
    assert len(found) <= 1, found
    return found[0] if found else None


@pytest.fixture
def client():
    return TestClient(main.app, base_url='http://localhost')


def test_unknown_values_are_left_out_not_zero():
    s = read(metrics.render(snapshot()))
    assert find(s, 'home_check_up', check='gateway') == 1
    assert find(s, 'home_check_latency_seconds', check='gateway') is None
    assert find(s, 'home_check_latency_seconds', check='internet') == 0.07
    assert find(s, 'home_light_available', name='Gone') == 0
    assert find(s, 'home_light_on', name='Gone') is None
    assert find(s, 'home_light_brightness_ratio', name='Gone') is None
    assert find(s, 'home_speaker_volume_ratio', name='Den') is None


def test_lights_report_white_temperature_or_hue_never_both():
    s = read(metrics.render(snapshot()))
    assert find(s, 'home_light_color_temperature_kelvin', name='White') == 5524
    assert find(s, 'home_light_hue_degrees', name='White') is None
    assert find(s, 'home_light_hue_degrees', name='Blue') == pytest.approx(240)
    assert find(s, 'home_light_brightness_ratio', name='Blue') == pytest.approx(0.2)
    assert find(s, 'home_light_on', name='Dark') == find(s, 'home_light_brightness_ratio', name='Dark') == 0


def test_white_set_as_a_color_is_not_recorded_as_red():
    def lit(rgb):
        ha = {'connected': True, 'lights': [light('lamp', 'on', brightness=255, rgb_color=rgb)]}
        s = read(metrics.render(snapshot(homeassistant=ha)))
        return find(s, 'home_light_hue_degrees', name='Lamp'), find(s, 'home_light_plain_white', name='Lamp')
    assert lit([255, 255, 255]) == lit([255, 252, 248]) == lit([0, 0, 0]) == (None, 1)
    assert lit([255, 0, 0]) == (0, None)


def test_scenes_start_at_zero_so_first_use_is_a_change():
    s = read(metrics.render(snapshot()))
    assert find(s, 'home_scene_last_activated_timestamp_seconds', scene='cozy') == 1798588800
    assert find(s, 'home_scene_last_activated_timestamp_seconds', scene='party') == 0
    assert find(s, 'home_scene_last_activated_timestamp_seconds', scene='red') is None


def test_only_bulbs_count_as_matter_devices_and_titles_stay_out():
    page = metrics.render(snapshot())
    assert find(read(page), 'home_matter_device_visible', name='Lamp') == 0
    assert b'Matter Server' not in page and b'Private song' not in page
    assert find(read(page), 'home_speaker_state', name='Den', state='other') == 1


def test_offline_home_assistant_drops_its_readings():
    s = read(metrics.render(snapshot(homeassistant={'connected': False, 'reason': 'unreachable', 'lights': []})))
    assert find(s, 'home_assistant_up') == 0
    assert not [k for k in s if k.startswith(('home_light_', 'home_speaker_', 'home_assistant_response'))]


def test_stale_snapshot_leaves_only_counters_and_last_collection_time(client, monkeypatch):
    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    monkeypatch.setattr(main.monitor, 'collected_at', 1798588800)
    for stalled in [snapshot(updated_at=old), None]:
        monkeypatch.setattr(main.monitor, 'snapshot', stalled)
        response = client.get('/metrics')
        assert response.status_code == 200
        s = read(response.content)
        assert find(s, 'home_check_up', check='internet') is None
        assert find(s, 'home_check_misses_total', check='gateway', reason='refused') is not None
        assert find(s, 'home_last_collection_timestamp_seconds') == 1798588800


def test_last_collection_time_is_left_out_before_the_first_one():
    assert find(read(metrics.render(None)), 'home_last_collection_timestamp_seconds') is None


def test_metrics_keep_the_host_check(client):
    assert client.get('/metrics', headers={'Host': 'untrusted.example'}).status_code == 403


def test_misses_and_outages_are_counted(monkeypatch, tmp_path):
    monkeypatch.setattr(main, 'STATE_DIR', tmp_path)
    monkeypatch.setattr(main, 'FAILS_BEFORE_ALERT', 3)
    before = read(metrics.render(None))
    monitor = main.Monitor()
    ok = {'ok': True, 'latency_ms': 5, 'detail': 'Responding'}
    monitor.debounce({'internet': ok})
    for _ in range(3):
        monitor.debounce({'internet': {'ok': False, 'latency_ms': None, 'detail': 'HTTP 503'}})
    monitor.debounce({'internet': ok})
    after = read(metrics.render(None))

    def change(metric, **labels):
        return find(after, metric, check='internet', **labels) - find(before, metric, check='internet', **labels)
    assert change('home_check_misses_total', reason='http_error') == 3
    assert change('home_check_outages_total') == 1
    assert change('home_check_outage_seconds_total') >= 20


def test_command_results_are_counted(client, monkeypatch):
    monkeypatch.setattr(main.monitor, 'ha_states', AsyncMock(return_value={'connected': False, 'lights': []}))
    before = read(metrics.render(None))
    headers = {'X-Dashboard-Request': '1'}
    client.post('/api/lights', headers=headers, json={'entity_id': 'light.test', 'action': 'turn_off'})
    client.post('/api/lights', headers=headers, json={'entity_id': 'switch.test', 'action': 'turn_off'})
    after = read(metrics.render(None))
    for result in ['failed', 'rejected']:
        assert find(after, 'home_commands_total', kind='light', result=result) \
            - find(before, 'home_commands_total', kind='light', result=result) == 1


def test_grafana_dashboards_only_use_metrics_the_app_exports():
    exported = set(re.findall(r'^# TYPE (\w+)', metrics.render(snapshot()).decode(), re.M))
    dashboards = sorted((ROOT / 'monitoring/grafana/dashboards').glob('*.json'))
    assert dashboards
    for path in dashboards:
        json.loads(path.read_text())
        assert set(re.findall(r'\bhome_[a-z_]+', path.read_text())) <= exported, path.name


def test_history_links_open_real_dashboards():
    page = (ROOT / 'app/static/index.html').read_text()
    uids = {json.loads(p.read_text())['uid'] for p in (ROOT / 'monitoring/grafana/dashboards').glob('*.json')}
    assert set(re.findall(r'/grafana/d/([\w-]+)', page)) == uids
