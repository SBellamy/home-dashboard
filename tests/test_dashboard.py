import asyncio
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest

from app import main

@pytest.fixture
def client():
    return TestClient(main.app, base_url='http://localhost')

def test_cross_site_commands_and_rebinding_are_rejected(client):
    payload = {'entity_id': 'light.test', 'action': 'turn_off'}
    assert client.post('/api/lights', json=payload).status_code == 403
    assert client.post('/api/lights', json=payload, headers={
        'X-Dashboard-Request': '1', 'Origin': 'https://untrusted.example'}).status_code == 403
    assert client.get('/api/status', headers={'Host': 'untrusted.example'}).status_code == 403

def test_disconnected_commands_do_not_reach_home_assistant(client, monkeypatch):
    ha = AsyncMock(return_value={'connected': False, 'lights': []})
    monkeypatch.setattr(main.monitor, 'ha_states', ha)
    response = client.post('/api/lights', headers={'X-Dashboard-Request': '1'},
                           json={'entity_id': 'light.test', 'action': 'turn_off'})
    assert response.status_code == 409

def test_light_command_is_limited_to_current_lights(client, monkeypatch):
    monkeypatch.setattr(main.monitor, 'ha_states', AsyncMock(return_value={
        'connected': True, 'lights': [{'entity_id': 'light.allowed'}]}))
    sender = AsyncMock()
    monkeypatch.setattr(main.monitor, 'client', sender)
    response = client.post('/api/lights', headers={'X-Dashboard-Request': '1'},
                           json={'entity_id': 'light.other', 'action': 'turn_off'})
    assert response.status_code == 404
    sender.post.assert_not_called()

def test_light_action_payload_and_token_remain_server_side(client, monkeypatch):
    monkeypatch.setattr(main, 'HA_TOKEN', 'private-test-value')
    monkeypatch.setattr(main.monitor, 'ha_states', AsyncMock(return_value={
        'connected': True, 'lights': [{'entity_id': 'light.allowed'}]}))
    response = httpx.Response(200, json=[], request=httpx.Request('POST', 'http://homeassistant.local'))
    sender = AsyncMock()
    sender.post.return_value = response
    monkeypatch.setattr(main.monitor, 'client', sender)
    monkeypatch.setattr(main.monitor, 'sample', AsyncMock())
    result = client.post('/api/lights', headers={'X-Dashboard-Request': '1'},
        json={'entity_id': 'light.allowed', 'action': 'turn_on', 'brightness_pct': 45})
    assert result.status_code == 200
    assert 'private-test-value' not in result.text
    kwargs = sender.post.call_args.kwargs
    assert kwargs['json'] == {'entity_id': 'light.allowed', 'brightness_pct': 45}
    assert kwargs['headers']['Authorization'] == 'Bearer private-test-value'

def test_multiple_fabrics_do_not_double_count_a_bulb(monkeypatch):
    monkeypatch.setattr(main, 'CONFIG', {'bulbs': []})
    monitor = main.Monitor()
    monitor.services = {'fabric1': {'server': 'bulb.local', 'kind': 'matter', 'addresses': ['fe80::1']},
                        'fabric2': {'server': 'bulb.local', 'kind': 'matter', 'addresses': ['fe80::1']}}
    assert len(monitor.devices()) == 1
    assert monitor.devices()[0]['addresses'] == ['fe80::1']

def test_snapshot_never_implies_discovered_bulbs_are_on(monkeypatch):
    monkeypatch.setattr(main, 'CONFIG', {'bulbs': [{'hostname': 'bulb.local', 'name': 'Bulb'}]})
    device = main.Monitor().devices()[0]
    assert not device['discovered']
    assert 'state' not in device

def test_status_refuses_old_data(client, monkeypatch):
    monkeypatch.setattr(main.monitor, 'snapshot', {
        'updated_at': (datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat()})
    assert client.get('/api/status').status_code == 503

def test_ha_attributes_are_allowlisted():
    states = [{'entity_id': 'light.test', 'state': 'off', 'attributes': {
        'friendly_name': 'Desk', 'private_custom_value': 'hidden'}},
        {'entity_id': 'sensor.private', 'state': 'secret', 'attributes': {}}]
    assert len(main.summarize_lights(states)) == 1
    assert 'hidden' not in json.dumps(main.summarize_lights(states))

def test_matter_temperature_metadata_stays_inside_command_contract():
    states = [{'entity_id': 'light.bulb', 'state': 'on', 'attributes': {
        'friendly_name': 'Ceiling 3 ', 'min_color_temp_kelvin': 15,
        'max_color_temp_kelvin': 6535}}]
    light = main.summarize_lights(states)[0]
    assert light['name'] == 'Ceiling 3'
    for field in ['min_color_temp_kelvin', 'max_color_temp_kelvin']:
        main.LightCommand(entity_id='light.bulb', action='turn_on', color_temp_kelvin=light[field])

def test_ha_discovery_uses_only_selected_private_server(monkeypatch):
    monkeypatch.setattr(main, 'HA_URL', 'http://homeassistant.local')
    monkeypatch.setattr(main, 'HA_MDNS_SERVER', 'selected.local')
    monitor = main.Monitor()
    monitor.services = {'other': {'kind': 'homeassistant', 'server': 'other.local', 'port': 80,
                                 'addresses': ['10.0.0.20']}}
    assert monitor.ha_endpoint() == 'http://homeassistant.local'
    monitor.services['chosen'] = {'kind': 'homeassistant', 'server': 'selected.local', 'port': 8123,
                                  'addresses': ['8.8.8.8', '127.0.0.1', '10.0.0.42']}
    assert monitor.ha_endpoint() == 'http://10.0.0.42:8123'

def test_https_discovery_preserves_certificate_hostname(monkeypatch):
    monkeypatch.setattr(main, 'HA_URL', 'https://homeassistant.local')
    monkeypatch.setattr(main, 'HA_MDNS_SERVER', 'selected.local')
    monitor = main.Monitor()
    monitor.services = {'chosen': {'kind': 'homeassistant', 'server': 'selected.local', 'port': 443,
                                   'addresses': ['10.0.0.42']}}
    assert monitor.ha_endpoint() == 'https://homeassistant.local'

def test_http_probe_rejects_captive_portal():
    monitor = main.Monitor()
    monitor.client = AsyncMock()
    monitor.client.get.return_value = httpx.Response(200)
    assert asyncio.run(monitor.http_probe('https://www.gstatic.com/generate_204', 204))['ok'] is False

@pytest.mark.parametrize('payload', [
    {'entity_id': 'switch.test', 'action': 'turn_off'},
    {'entity_id': 'light.test', 'action': 'delete'},
    {'entity_id': 'light.test', 'action': 'turn_on', 'brightness_pct': 101},
])
def test_invalid_command_is_rejected(client, payload):
    assert client.post('/api/lights', json=payload, headers={'X-Dashboard-Request': '1'}).status_code == 422

def test_matter_server_is_labelled_not_counted_as_light(monkeypatch):
    monkeypatch.setattr(main, 'HA_MDNS_SERVER', 'ha.local')
    monkeypatch.setattr(main, 'CONFIG', {'bulbs': [{'name': 'Lamp', 'hostname': 'BULB.local'}]})
    monitor = main.Monitor()
    monitor.services = {
        'ha': {'kind': 'homeassistant', 'server': 'ha.local', 'port': 8123, 'addresses': ['10.0.0.209']},
        'srv': {'kind': 'matter', 'server': '525400A918040000.local', 'port': 5540, 'addresses': ['10.0.0.209', 'fe80::1']},
        'bulb': {'kind': 'matter', 'server': 'BULB.local', 'port': 5540, 'addresses': ['10.0.0.131']},
        'other': {'kind': 'matter', 'server': 'stranger.local', 'port': 5540, 'addresses': ['10.0.0.50']},
    }
    by_id = {d['id']: d for d in monitor.devices()}
    assert by_id['bulb.local']['role'] == 'light'
    server = by_id['525400a918040000.local']
    assert (server['name'], server['role'], server['last_known_ipv4']) == ('Matter Server', 'matter-server', '10.0.0.209')
    assert by_id['stranger.local']['role'] == 'unknown'

def _probe(ok, detail='Responding'):
    return {'ok': ok, 'latency_ms': 5 if ok else None, 'detail': detail}

def test_single_miss_is_retrying_not_an_outage(monkeypatch, tmp_path):
    monkeypatch.setattr(main, 'STATE_DIR', tmp_path)
    monkeypatch.setattr(main, 'FAILS_BEFORE_ALERT', 3)
    monitor = main.Monitor()
    monitor.debounce({'gateway': _probe(True)})
    checks = monitor.debounce({'gateway': _probe(False, 'Timed out')})
    assert checks['gateway']['ok'] is True and checks['gateway']['retrying']
    assert 'Timed out' in checks['gateway']['detail']
    assert not monitor.events
    assert (tmp_path / 'probe-misses.jsonl').read_text().count('Timed out') == 1

def test_consecutive_misses_raise_event_with_reason_and_duration(monkeypatch, tmp_path):
    monkeypatch.setattr(main, 'STATE_DIR', tmp_path)
    monkeypatch.setattr(main, 'FAILS_BEFORE_ALERT', 3)
    monitor = main.Monitor()
    monitor.debounce({'gateway': _probe(True)})
    for _ in range(3):
        checks = monitor.debounce({'gateway': _probe(False, 'Connection refused')})
    assert checks['gateway']['ok'] is False
    failed = monitor.events[0]
    assert failed['ok'] is False and failed['reason'] == 'Connection refused'
    assert '3 misses' in failed['message']
    monitor.debounce({'gateway': _probe(True)})
    assert monitor.events[0]['message'].startswith('Connection restored after ')

def test_events_survive_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(main, 'STATE_DIR', tmp_path)
    monkeypatch.setattr(main, 'FAILS_BEFORE_ALERT', 1)
    first = main.Monitor()
    first.debounce({'dns': _probe(True)})
    first.debounce({'dns': _probe(False, 'Lookup failed')})
    assert main.Monitor().events[0]['reason'] == 'Lookup failed'

def test_http_probe_reports_timeout():
    monitor = main.Monitor()
    monitor.client = AsyncMock()
    monitor.client.get.side_effect = httpx.ReadTimeout('slow')
    assert asyncio.run(monitor.http_probe('http://10.0.0.1/'))['detail'] == 'Timed out'

def test_devices_report_whether_ha_can_control_each_bulb(monkeypatch):
    monkeypatch.setattr(main, 'CONFIG', {'bulbs': [
        {'name': 'Lamp', 'hostname': 'A.local', 'entity_id': 'light.living_room_lamp'},
        {'name': 'Ceiling 1', 'hostname': 'B.local'},
        {'name': 'Spare', 'hostname': 'C.local'}]})
    monitor = main.Monitor()
    lights = [{'entity_id': 'light.living_room_lamp', 'name': 'Lamp', 'state': 'on'},
              {'entity_id': 'light.living_room_ceiling_1', 'name': 'Ceiling 1', 'state': 'unavailable'}]
    by_name = {d['name']: d for d in monitor.devices(lights)}
    assert by_name['Lamp']['ha_state'] == 'on'
    assert (by_name['Ceiling 1']['ha_entity_id'], by_name['Ceiling 1']['ha_state']) == ('light.living_room_ceiling_1', 'unavailable')
    assert by_name['Spare']['ha_state'] is None and by_name['Spare']['ha_connected']
    offline = {d['name']: d for d in monitor.devices(None)}
    assert offline['Lamp']['ha_connected'] is False and offline['Lamp']['ha_entity_id'] == 'light.living_room_lamp'
