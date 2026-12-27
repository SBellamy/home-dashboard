from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import httpx
import pytest

from app import main, music

HEADERS = {'X-Dashboard-Request': '1'}
SPEAKER = {'entity_id': 'media_player.den', 'state': 'playing', 'attributes': {
    'device_class': 'speaker', 'friendly_name': 'Den', 'volume_level': 0.35, 'supported_features': 16384 | 1 | 4,
    'media_title': 'Song', 'entity_picture': 'https://outside.example/art.jpg', 'secret': 'x',
    'entity_picture_local': '/api/media_player_proxy/media_player.den?token=private-art-token'}}
TV = {'entity_id': 'media_player.tv', 'state': 'off', 'attributes': {'friendly_name': 'TV'}}


def reply(status=200, **kwargs):
    return httpx.Response(status, request=httpx.Request('GET', 'http://ha/'), **kwargs)


@pytest.fixture
def client():
    return TestClient(main.app, base_url='http://localhost')


@pytest.fixture
def sender(monkeypatch):
    monkeypatch.setattr(main, 'HA_TOKEN', 'private-test-value')
    monkeypatch.setattr(main.monitor, 'ha_states', AsyncMock(return_value={
        'connected': True, 'reason': None, 'players': music.summarize_players([SPEAKER, TV])}))
    sender = AsyncMock()
    sender.post.return_value = reply()
    monkeypatch.setattr(main.monitor, 'client', sender)
    return sender


def test_players_are_speakers_only_and_hide_the_artwork_token():
    players = music.summarize_players([SPEAKER, TV])
    assert [p['entity_id'] for p in players] == ['media_player.den']
    assert players[0]['volume_pct'] == 35
    assert players[0]['can']['pause'] and not players[0]['can']['next']
    assert 'private-art-token' not in str(players) and 'secret' not in str(players)
    assert players[0]['art'].startswith('/api/music/art/media_player.den?v=')


def test_idle_speaker_has_unknown_volume_not_zero():
    idle = {'entity_id': 'media_player.den', 'state': 'off', 'attributes': {'device_class': 'speaker'}}
    assert music.summarize_players([idle])[0]['volume_pct'] is None


def test_outside_artwork_urls_are_never_used():
    for url in ['https://outside.example/a.jpg', '/api/states', '/api/media_player_proxy/../states']:
        assert music.art_path({'attributes': {'entity_picture': url}}) is None


def test_stations_are_unique_and_public_list_omits_ids():
    assert len({s['key'] for s in music.STATIONS}) == len({s['uuid'] for s in music.STATIONS}) == len(music.STATIONS)
    assert all('uuid' not in s for s in music.public_stations())


def test_station_plays_through_home_assistant(client, sender):
    r = client.post('/api/music', headers=HEADERS, json={
        'entity_id': 'media_player.den', 'action': 'station', 'station_id': 'groove_salad'})
    assert r.status_code == 200 and 'private-test-value' not in r.text
    assert sender.post.call_args.args[0].endswith('/api/services/media_player/play_media')
    payload = sender.post.call_args.kwargs['json']
    assert payload['entity_id'] == 'media_player.den'
    assert payload['media_content_id'] == 'media-source://radio_browser/' + music.BY_KEY['groove_salad']['uuid']


@pytest.mark.parametrize('action,extra,service,expected', [
    ('volume', {'volume_pct': 0}, 'volume_set', {'volume_level': 0}),
    ('unmute', {}, 'volume_mute', {'is_volume_muted': False}),
    ('pause', {}, 'media_pause', {})])
def test_controls_map_to_services(client, sender, action, extra, service, expected):
    assert client.post('/api/music', headers=HEADERS, json={
        'entity_id': 'media_player.den', 'action': action, **extra}).status_code == 200
    assert sender.post.call_args.args[0].endswith('/' + service)
    assert sender.post.call_args.kwargs['json'] == {'entity_id': 'media_player.den', **expected}


@pytest.mark.parametrize('body,headers,status', [
    ({'action': 'stop'}, {}, 403),
    ({'action': 'stop'}, HEADERS | {'Origin': 'https://other.example'}, 403),
    ({'action': 'stop', 'entity_id': 'media_player.tv'}, HEADERS, 404),
    ({'action': 'stop', 'entity_id': 'light.den'}, HEADERS, 422),
    ({'action': 'station', 'station_id': 'unknown'}, HEADERS, 404),
    ({'action': 'station'}, HEADERS, 404),
    ({'action': 'volume'}, HEADERS, 422),
    ({'action': 'volume', 'volume_pct': 101}, HEADERS, 422)])
def test_bad_commands_never_reach_home_assistant(client, sender, body, headers, status):
    r = client.post('/api/music', headers=headers, json={'entity_id': 'media_player.den', **body})
    assert r.status_code == status
    sender.post.assert_not_called()


def test_artwork_is_passed_through_only_when_it_is_an_image(client, sender):
    sender.get.side_effect = [reply(json=SPEAKER), reply(content=b'img', headers={'content-type': 'image/jpeg'})]
    r = client.get('/api/music/art/media_player.den')
    assert (r.status_code, r.content, r.headers['content-type']) == (200, b'img', 'image/jpeg')
    sender.get.side_effect = [reply(json=SPEAKER), reply(content=b'<svg/>', headers={'content-type': 'image/svg+xml'})]
    assert client.get('/api/music/art/media_player.den').status_code == 404
    sender.get.side_effect = [reply(json=TV)]
    assert client.get('/api/music/art/media_player.tv').status_code == 404


def test_music_status_when_home_assistant_is_down(client, monkeypatch):
    monkeypatch.setattr(main.monitor, 'ha_states', AsyncMock(return_value={
        'connected': False, 'reason': 'unreachable', 'lights': []}))
    data = client.get('/api/music').json()
    assert not data['connected'] and data['players'] == [] and data['stations']
