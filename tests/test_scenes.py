from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest

from app import main
from app.scenes import SCENES, BY_KEY, scene_config, summarize_scenes


def bulbs(modes=None):
    return [{'entity_id': f'light.bulb_{i}', 'supported_color_modes': modes or ['hs', 'color_temp'],
             'min_color_temp_kelvin': 2200, 'max_color_temp_kelvin': 6500} for i in range(4)]


def test_native_library_has_unique_ids_and_valid_targets():
    assert len(SCENES) == 20
    assert len({s['config_id'] for s in SCENES}) == 20
    for preset in SCENES:
        config = scene_config(preset, bulbs())
        assert len(config['entities']) == 4
        for state in config['entities'].values():
            assert state['state'] == 'on'
            assert 1 <= state['brightness'] <= 255
            if state['color_mode'] == 'color_temp':
                assert 2200 <= state['color_temp_kelvin'] <= 6500
            else:
                assert 0 <= state['hs_color'][0] <= 360
                assert 0 <= state['hs_color'][1] <= 100


def test_green_is_uniform_and_party_distributes_four_colors():
    green = scene_config(BY_KEY['green'], bulbs())['entities']
    assert len({tuple(s['hs_color']) for s in green.values()}) == 1
    party = scene_config(BY_KEY['party'], bulbs())['entities']
    assert len({tuple(s['hs_color']) for s in party.values()}) == 4
    # These are saved states, not a flashing effect or a background loop.
    assert all('effect' not in s for s in party.values())


def test_onoff_bulbs_do_not_receive_unsupported_attributes():
    config = scene_config(BY_KEY['party'], bulbs(['onoff']))
    assert all(s == {'state': 'on'} for s in config['entities'].values())


def test_scene_registry_matches_config_id_not_assumed_entity_name():
    scenes = summarize_scenes([{'entity_id': 'scene.green_2', 'state': 'unknown',
                                'attributes': {'id': 'ratnest_green'}},
                               {'entity_id': 'scene.other', 'state': 'unknown',
                                'attributes': {'id': 'another_scene'}}])
    green = next(s for s in scenes if s['key'] == 'green')
    assert green['entity_id'] == 'scene.green_2'
    assert green['available']
    assert green['last_activated'] is None
    assert not next(s for s in scenes if s['key'] == 'party')['available']


@pytest.fixture
def client():
    return TestClient(main.app, base_url='http://localhost')


def test_scene_activation_calls_native_ha_scene(client, monkeypatch):
    monkeypatch.setattr(main.monitor, 'ha_states', AsyncMock(return_value={
        'connected': True, 'scenes': [{'key': 'green', 'name': 'Green', 'available': True,
                                      'entity_id': 'scene.green_2'}]}))
    sender = AsyncMock()
    sender.post.return_value = httpx.Response(200, request=httpx.Request('POST', 'http://ha/api'))
    monkeypatch.setattr(main.monitor, 'client', sender)
    monkeypatch.setattr(main.monitor, 'sample', AsyncMock())
    result = client.post('/api/scenes', json={'scene_id': 'green'}, headers={'X-Dashboard-Request': '1'})
    assert result.status_code == 200
    assert sender.post.call_args.args[0].endswith('/api/services/scene/turn_on')
    assert sender.post.call_args.kwargs['json'] == {'entity_id': 'scene.green_2'}


def test_scene_activation_rejects_other_entities_and_cross_origin(client):
    assert client.post('/api/scenes', json={'scene_id': 'green'}).status_code == 403
    assert client.post('/api/scenes', json={'scene_id': 'some_other_scene'},
                       headers={'X-Dashboard-Request': '1'}).status_code == 404
    assert client.post('/api/scenes', json={'scene_id': 'green'},
                       headers={'X-Dashboard-Request': '1', 'Origin': 'https://other.example'}).status_code == 403


def test_missing_native_scene_is_not_silently_replaced_with_app_preset(client, monkeypatch):
    monkeypatch.setattr(main.monitor, 'ha_states', AsyncMock(return_value={'connected': True, 'scenes': []}))
    assert client.post('/api/scenes', json={'scene_id': 'green'},
                       headers={'X-Dashboard-Request': '1'}).status_code == 409
