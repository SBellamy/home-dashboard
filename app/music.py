"""Speakers in Home Assistant, and the starter radio stations for the Music page."""
import hashlib

# Home Assistant's media_player feature flags.
PAUSE, VOLUME_SET, VOLUME_MUTE, PREVIOUS, NEXT, STOP, PLAY = 1, 4, 8, 16, 32, 4096, 16384
ART_PREFIX = '/api/media_player_proxy/'

SERVICES = {'play': 'media_play', 'pause': 'media_pause', 'stop': 'media_stop',
            'next': 'media_next_track', 'previous': 'media_previous_track',
            'volume': 'volume_set', 'mute': 'volume_mute', 'unmute': 'volume_mute',
            'station': 'play_media'}


def station(key, name, description, colors, uuid):
    return dict(key=key, name=name, description=description, colors=colors, uuid=uuid)


# UUIDs are Radio Browser station IDs; Home Assistant resolves the stream itself.
STATIONS = [
    station('kexp', 'KEXP', 'Seattle. New music, hand-picked.', ['#f2a33a', '#b8432f'], 'dd02972f-8d91-449d-8d64-bd636a4a9ed0'),
    station('groove_salad', 'Groove Salad', 'SomaFM. Chilled beats and grooves.', ['#5fbf7a', '#1f6b5c'], '960cf833-0601-11e8-ae97-52543be04c81'),
    station('drone_zone', 'Drone Zone', 'SomaFM. Slow, spacious ambient.', ['#3b5b8c', '#1b2440'], '960eb2e9-0601-11e8-ae97-52543be04c81'),
    station('secret_agent', 'Secret Agent', 'SomaFM. Spy lounge and soundtracks.', ['#a63446', '#2b1b2e'], '960c7c81-0601-11e8-ae97-52543be04c81'),
    station('underground_80s', 'Underground 80s', 'SomaFM. Early synthpop and new wave.', ['#ff4fa3', '#5a3fd6'], '9614b5e5-0601-11e8-ae97-52543be04c81'),
    station('beat_blender', 'Beat Blender', 'SomaFM. Late-night deep house.', ['#7a4fe0', '#1f3f8f'], '960eb232-0601-11e8-ae97-52543be04c81'),
    station('radio_paradise', 'Radio Paradise', 'An eclectic mix, no ads.', ['#38a9c9', '#e0a458'], '4aad9a26-15ef-4c13-a947-74c483181b4f'),
    station('nts_1', 'NTS 1', 'London. Something different every hour.', ['#d9d9d9', '#4a4a4a'], '961e6cac-0601-11e8-ae97-52543be04c81'),
    station('jazz24', 'Jazz24', 'Jazz, day and night.', ['#d08a3c', '#3c2a4d'], 'c60cb1ef-b88f-4bbc-a24b-e911a534259f'),
    station('classical_king', 'Classical KING', 'Seattle. Classical music.', ['#c9b27c', '#5a4632'], 'a3a37dbb-823d-49da-88f9-9d22e308c0c1'),
    station('kutx', 'KUTX', 'Austin. Indie, soul, and local acts.', ['#e8663d', '#2f7f86'], '694bc694-cd35-4224-b622-630b735af327'),
    station('wfmu', 'WFMU', 'New Jersey. Freeform and unpredictable.', ['#8fbf3f', '#c23f6b'], '61d90ec1-615e-489b-a175-110076596a3b'),
]
BY_KEY = {item['key']: item for item in STATIONS}


def public_stations():
    return [{key: item[key] for key in ['key', 'name', 'description', 'colors']} for item in STATIONS]


def is_speaker(state):
    # Cast TVs are media players too. Only speakers belong on the Music page.
    return (state.get('entity_id', '').startswith('media_player.')
            and state.get('attributes', {}).get('device_class') == 'speaker')


def art_path(state):
    """HA's own artwork proxy path, or None. Outside URLs are never fetched."""
    attributes = state.get('attributes', {})
    for key in ('entity_picture_local', 'entity_picture'):
        path = attributes.get(key)
        if isinstance(path, str) and path.startswith(ART_PREFIX) and '..' not in path:
            return path
    return None


def summarize_players(states):
    """Allowlist public speaker data. HA's artwork path carries a token, so it stays here."""
    players = []
    for state in filter(is_speaker, states):
        a = state.get('attributes', {})
        features, volume, art = a.get('supported_features') or 0, a.get('volume_level'), art_path(state)
        players.append({
            'entity_id': state['entity_id'],
            'name': a.get('friendly_name', state['entity_id']).strip(),
            'state': state['state'],
            'title': a.get('media_title'), 'artist': a.get('media_artist'),
            'album': a.get('media_album_name'), 'app': a.get('app_name'),
            # HA reports no volume while a Cast speaker is idle.
            'volume_pct': round(volume * 100) if isinstance(volume, (int, float)) else None,
            'muted': bool(a.get('is_volume_muted')),
            'can': {name: bool(features & flag) for name, flag in [
                ('play', PLAY), ('pause', PAUSE), ('stop', STOP), ('next', NEXT),
                ('previous', PREVIOUS), ('volume', VOLUME_SET), ('mute', VOLUME_MUTE)]},
            'art': f"/api/music/art/{state['entity_id']}?v={hashlib.sha256(art.encode()).hexdigest()[:12]}" if art else None,
        })
    return players


def service_call(action, entity_id, volume_pct=None, station_key=None):
    """The HA media_player service and payload for one dashboard action."""
    payload = {'entity_id': entity_id}
    if action == 'volume':
        payload['volume_level'] = volume_pct / 100
    elif action in ('mute', 'unmute'):
        payload['is_volume_muted'] = action == 'mute'
    elif action == 'station':
        item = BY_KEY[station_key]
        payload |= {'media_content_id': f"media-source://radio_browser/{item['uuid']}",
                    'media_content_type': 'music',
                    'extra': {'title': item['name'], 'stream_type': 'LIVE'}}
    return SERVICES[action], payload
