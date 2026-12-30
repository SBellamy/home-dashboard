"""Prometheus metrics, built from the same snapshot the dashboard page shows."""
import colorsys
from datetime import datetime

from prometheus_client import CollectorRegistry, Counter, disable_created_metrics, generate_latest
from prometheus_client.core import GaugeMetricFamily

CONTENT_TYPE = 'text/plain; version=0.0.4; charset=utf-8'
CHECKS = ['gateway', 'internet', 'dns']
MISS_REASONS = {'Timed out': 'timeout', 'Connection refused': 'refused',
                'Not reachable': 'unreachable', 'Lookup failed': 'lookup_failed'}
# Below this saturation a color looks white, and its hue means nothing (pure white has hue 0, red).
WHITE_SATURATION = 0.1
SPEAKER_STATES = ['playing', 'paused', 'idle', 'off', 'unavailable', 'other']
COMMAND_PATHS = {'/api/lights': 'light', '/api/scenes': 'scene', '/api/music': 'music'}

disable_created_metrics()
REGISTRY = CollectorRegistry()
MISSES = Counter('home_check_misses', 'Failed samples, including single ones the page shows as retrying.',
                 ['check', 'reason'], registry=REGISTRY)
OUTAGES = Counter('home_check_outages', 'Times a check was reported as failed.', ['check'], registry=REGISTRY)
OUTAGE_SECONDS = Counter('home_check_outage_seconds', 'Length of finished outages.', ['check'], registry=REGISTRY)
COMMANDS = Counter('home_commands', 'Light, scene and music commands sent from the dashboard.',
                   ['kind', 'result'], registry=REGISTRY)
COLLECTION_FAILURES = Counter('home_collection_failures', 'Status collections that ended in an error.', registry=REGISTRY)

# Start every known series at zero. Prometheus can't see an increase on a counter
# whose first sample is already 1, so the first miss after a restart would be lost.
for _check in CHECKS:
    OUTAGES.labels(_check)
    OUTAGE_SECONDS.labels(_check)
    for _reason in ['lookup_failed'] if _check == 'dns' else ['timeout', 'refused', 'unreachable', 'http_error']:
        MISSES.labels(_check, _reason)
for _kind in COMMAND_PATHS.values():
    for _result in ['ok', 'failed', 'rejected']:
        COMMANDS.labels(_kind, _result)


def record_miss(check, detail):
    MISSES.labels(check, MISS_REASONS.get(detail, 'http_error')).inc()


def record_command(path, status_code):
    """409 means Home Assistant or the device was offline, so it counts as a failure."""
    kind = COMMAND_PATHS.get(path)
    if kind:
        result = 'ok' if status_code < 400 else 'failed' if status_code == 409 or status_code >= 500 else 'rejected'
        COMMANDS.labels(kind, result).inc()


def timestamp(iso):
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return 0


class SnapshotCollector:
    """Gauges for one snapshot. A value that isn't known is left out, never sent as 0."""

    def __init__(self, snapshot, collected_at):
        self.snapshot = snapshot
        self.collected_at = collected_at

    def collect(self):
        families = {}

        def gauge(metric, help_text, value, /, **labels):
            family = families.setdefault(metric, GaugeMetricFamily(metric, help_text, labels=list(labels)))
            if value is not None:
                family.add_metric([str(v) for v in labels.values()], value)

        gauge('home_last_collection_timestamp_seconds', 'When status was last collected.', self.collected_at)
        s = self.snapshot
        if not s:
            yield from families.values()
            return
        gauge('home_collection_duration_seconds', 'How long the last collection took.', s.get('collection_seconds'))
        for key, check in s['checks'].items():
            gauge('home_check_up', 'Whether the page reports the check as working.', int(check['ok']), check=key)
            latency = check['latency_ms']
            gauge('home_check_latency_seconds', 'Response time of the last successful sample.',
                  None if latency is None else latency / 1000, check=key)
        ha = s['homeassistant']
        gauge('home_assistant_up', 'Whether Home Assistant answered.', int(ha['connected']))
        gauge('home_assistant_response_seconds', 'How long Home Assistant took to return its states.',
              ha.get('response_seconds') if ha['connected'] else None)
        for light in ha['lights']:
            self.light(gauge, light)
        for device in s['devices']:
            if device['role'] == 'light':
                gauge('home_matter_device_visible', 'Whether the bulb is advertising on the network.',
                      int(device['discovered']), device=device['id'], name=device['name'])
        for scene in ha.get('scenes', []):
            # 0 until first used, so the first activation is a visible change.
            gauge('home_scene_last_activated_timestamp_seconds', 'When the scene last ran, from any app or voice.',
                  timestamp(scene['last_activated']) if scene['available'] else None,
                  scene=scene['key'], name=scene['name'])
        for player in ha.get('players', []):
            labels = {'entity_id': player['entity_id'], 'name': player['name']}
            state = player['state'] if player['state'] in SPEAKER_STATES else 'other'
            for option in SPEAKER_STATES:
                gauge('home_speaker_state', '1 for the state the speaker is in.', int(option == state),
                      **labels, state=option)
            volume = player['volume_pct']
            gauge('home_speaker_volume_ratio', 'Speaker volume. Unknown while idle.',
                  None if volume is None else volume / 100, **labels)
        yield from families.values()

    @staticmethod
    def light(gauge, light):
        labels = {'entity_id': light['entity_id'], 'name': light['name']}
        known, on = light['state'] in ('on', 'off'), light['state'] == 'on'
        gauge('home_light_available', 'Whether Home Assistant can control the light.', int(known), **labels)
        gauge('home_light_on', 'Whether the light is on.', int(on) if known else None, **labels)
        brightness = light['brightness'] / 255 if on and light['brightness'] is not None else 0 if known and not on else None
        gauge('home_light_brightness_ratio', 'Brightness. 0 while off.', brightness, **labels)
        kelvin, rgb = light['color_temp_kelvin'], light['rgb_color']
        gauge('home_light_color_temperature_kelvin', 'White temperature, while showing white.',
              kelvin if on else None, **labels)
        # HA also reports an RGB approximation of white, so hue only counts without a temperature.
        hue = white = None
        if on and rgb and not kelvin:
            hue, saturation, _ = colorsys.rgb_to_hsv(*(v / 255 for v in rgb))
            hue, white = (None, 1) if saturation < WHITE_SATURATION else (hue * 360, None)
        gauge('home_light_hue_degrees', 'Hue, while showing a color.', hue, **labels)
        gauge('home_light_plain_white', '1 while showing white set as a color, which has no temperature.', white, **labels)


def render(snapshot, collected_at=None):
    """The /metrics page. Pass None when the snapshot is missing or stale.

    The counters and the time of the last collection still show then, so its age keeps growing.
    """
    gauges = CollectorRegistry()
    gauges.register(SnapshotCollector(snapshot, collected_at))
    return generate_latest(REGISTRY) + generate_latest(gauges)
