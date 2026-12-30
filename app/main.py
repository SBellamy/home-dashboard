"""Local home dashboard. Observations are live; light commands require HA pairing."""
import asyncio
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sys
import time
import traceback
from urllib.parse import urlparse, urlunparse

import httpx
import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from zeroconf import IPVersion, ServiceInfo, ServiceStateChange, NonUniqueNameException
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf
from . import metrics, music
from .scenes import BY_KEY, summarize_scenes

ROOT = Path(__file__).resolve().parents[1]
for line in (ROOT / '.env').read_text().splitlines() if (ROOT / '.env').exists() else []:
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"\''))

def load_config():
    path = ROOT / 'config.local.json'
    return json.loads(path.read_text()) if path.exists() else json.loads((ROOT / 'config.example.json').read_text())

CONFIG = load_config()
HA_URL = os.environ.get('HA_URL', 'http://homeassistant.local:8123').rstrip('/')
HA_TOKEN = os.environ.get('HA_TOKEN', '')
HA_MDNS_SERVER = os.environ.get('HA_MDNS_SERVER', '').lower().rstrip('.')
SERVICES = ['_matter._tcp.local.', '_home-assistant._tcp.local.']
# A check is reported as failed only after this many misses in a row; single
# slow samples (common on the gateway's admin page) show as "retrying".
FAILS_BEFORE_ALERT = max(1, int(CONFIG.get('failures_before_alert', 3)))
STATE_DIR = Path(os.environ.get('DASHBOARD_STATE_DIR', ROOT / 'data' / 'dashboard'))
MISS_LOG_MAX_BYTES = 1_000_000

def log(message):
    print(f'{now()} {message}', file=sys.stderr, flush=True)

def load_events():
    try:
        events = json.loads((STATE_DIR / 'events.json').read_text())
        return [e for e in events if isinstance(e, dict)] if isinstance(events, list) else []
    except (OSError, ValueError):
        return []

def save_events(events):
    """Persist connection events so a restart doesn't erase the outage history."""
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_DIR / 'events.json.tmp'
        tmp.write_text(json.dumps(list(events)))
        tmp.replace(STATE_DIR / 'events.json')
    except OSError as exc:
        log(f'Could not save events to {STATE_DIR}: {exc}')

def record_miss(key, probe, misses):
    """Log every failed sample, including ones below the alert threshold."""
    log(f'{key} check missed ({misses} in a row): {probe["detail"]}')
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        path = STATE_DIR / 'probe-misses.jsonl'
        if path.exists() and path.stat().st_size > MISS_LOG_MAX_BYTES:
            path.replace(path.with_suffix('.jsonl.1'))
        with path.open('a') as f:
            f.write(json.dumps({'time': now(), 'check': key, 'detail': probe['detail'],
                                'consecutive': misses}) + '\n')
    except OSError:
        pass

def describe_duration(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return f'{seconds} s'
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f'{minutes} min {seconds} s' if seconds else f'{minutes} min'
    hours, minutes = divmod(minutes, 60)
    return f'{hours} h {minutes} min'

def now():
    return datetime.now(timezone.utc).isoformat()

def kelvin_bound(value, default):
    # Some Matter bulbs report nonsensical white-temperature metadata (e.g. 15 K).
    # Keep sliders inside the command API's accepted range.
    if not isinstance(value, (int, float)):
        return default
    return max(1000, min(10000, int(value)))

def summarize_lights(states):
    """Allowlist public light data. Never return HA's full entity attributes."""
    return [{
        'entity_id': x['entity_id'], 'name': x.get('attributes', {}).get('friendly_name', x['entity_id']).strip(),
        'state': x['state'], 'brightness': x.get('attributes', {}).get('brightness'),
        'rgb_color': x.get('attributes', {}).get('rgb_color'),
        'color_temp_kelvin': x.get('attributes', {}).get('color_temp_kelvin'),
        'supported_color_modes': x.get('attributes', {}).get('supported_color_modes', []),
        'min_color_temp_kelvin': kelvin_bound(x.get('attributes', {}).get('min_color_temp_kelvin'), 2000),
        'max_color_temp_kelvin': max(kelvin_bound(x.get('attributes', {}).get('min_color_temp_kelvin'), 2000),
            kelvin_bound(x.get('attributes', {}).get('max_color_temp_kelvin'), 6500)),
    } for x in states if x.get('entity_id', '').startswith('light.')]

class Monitor:
    def __init__(self):
        self.started = time.time()
        self.history = deque(maxlen=360)
        self.events = deque(load_events(), maxlen=100)
        self.misses = {}
        self.down_since = {}
        self.reported = {}
        self.services = {}
        self.discovery_error = None
        self.resolving = set()
        self.last = None
        self.snapshot = None
        self.collected_at = None
        self.client = None
        self.azc = None
        self.browser = None
        self.advertisement = None

    def service_changed(self, zeroconf, service_type, name, state_change):
        if state_change is ServiceStateChange.Removed:
            self.services.pop(name, None)
        else:
            task = asyncio.create_task(self.resolve(service_type, name))
            self.resolving.add(task)
            task.add_done_callback(self.resolving.discard)

    async def resolve(self, service_type, name):
        info = AsyncServiceInfo(service_type, name)
        try:
            if await info.async_request(self.azc.zeroconf, 2500):
                self.services[name] = {'server': info.server.rstrip('.'),
                    'addresses': info.parsed_scoped_addresses(), 'port': info.port,
                    'kind': 'matter' if service_type == SERVICES[0] else 'homeassistant'}
        except (OSError, asyncio.TimeoutError):
            self.discovery_error = 'Some discovery responses could not be read.'

    async def http_probe(self, url, expected=None):
        start = time.monotonic()
        try:
            r = await self.client.get(url)
            ok = r.status_code == expected if expected else 200 <= r.status_code < 400
            return {'ok': ok, 'latency_ms': round((time.monotonic()-start)*1000),
                    'detail': 'Responding' if ok else f'HTTP {r.status_code}'}
        except httpx.TimeoutException:
            return {'ok': False, 'latency_ms': None, 'detail': 'Timed out'}
        except httpx.ConnectError as exc:
            refused = 'refused' in str(exc).lower()
            return {'ok': False, 'latency_ms': None, 'detail': 'Connection refused' if refused else 'Not reachable'}
        except httpx.HTTPError:
            return {'ok': False, 'latency_ms': None, 'detail': 'Not reachable'}

    async def dns_probe(self):
        start = time.monotonic()
        try:
            await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo('example.com', 443), 4)
            return {'ok': True, 'latency_ms': round((time.monotonic()-start)*1000), 'detail': 'Resolving names'}
        except (OSError, asyncio.TimeoutError):
            return {'ok': False, 'latency_ms': None, 'detail': 'Lookup failed'}

    async def ha_states(self):
        if not HA_TOKEN:
            return {'connected': False, 'reason': 'setup', 'lights': [], 'url': HA_URL}
        start = time.monotonic()
        try:
            r = await self.client.get(self.ha_endpoint() + '/api/states', headers={'Authorization': f'Bearer {HA_TOKEN}'})
            elapsed = time.monotonic() - start
            if r.status_code in (401, 403):
                return {'connected': False, 'reason': 'credentials', 'lights': [], 'url': HA_URL}
            r.raise_for_status()
            states = r.json()
            return {'connected': True, 'reason': None, 'lights': summarize_lights(states),
                    'scenes': summarize_scenes(states), 'players': music.summarize_players(states), 'url': HA_URL,
                    'response_seconds': round(elapsed, 4)}
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            return {'connected': False, 'reason': 'unreachable', 'lights': [], 'url': HA_URL}

    def ha_endpoint(self):
        """Resolve only the explicitly selected HA server, without a host NSS module.

        Keep HTTPS on its original hostname for certificate verification. Never
        pick an arbitrary HA instance that happens to advertise on the LAN.
        """
        parsed = urlparse(HA_URL)
        if parsed.scheme != 'http' or not HA_MDNS_SERVER:
            return HA_URL
        for service in self.services.values():
            if service['kind'] != 'homeassistant' or service['server'].lower().rstrip('.') != HA_MDNS_SERVER:
                continue
            for address in service['addresses']:
                try:
                    ip = ipaddress.IPv4Address(address)
                except ipaddress.AddressValueError:
                    continue
                if ip.is_private and not ip.is_loopback and not ip.is_unspecified and not ip.is_link_local:
                    port = parsed.port or service['port']
                    return urlunparse(parsed._replace(netloc=f'{ip}:{port}')).rstrip('/')
        return HA_URL

    def devices(self, ha_lights=None):
        """Matter devices on the LAN. ha_lights (HA's light states, or None if HA is
        unreachable) adds whether Home Assistant can actually control each bulb."""
        by_entity = {l['entity_id']: l for l in ha_lights or []}
        by_name = {l['name'].lower(): l for l in ha_lights or []}
        # A bulb may advertise multiple Matter fabrics. Deduplicate by hostname.
        discovered = {}
        for service in self.services.values():
            if service['kind'] == 'matter':
                key = service['server'].lower()
                discovered.setdefault(key, set()).update(service['addresses'])
        result = []
        for index, bulb in enumerate(CONFIG.get('bulbs', [])):
            server = bulb['hostname'].lower()
            addresses = sorted(discovered.pop(server, set()))
            light = by_entity.get(bulb.get('entity_id')) or by_name.get(bulb.get('name', '').lower())
            result.append({'id': server, 'name': bulb.get('name', f'Bulb {index+1}'),
                'model': bulb.get('model', 'Matter device'), 'role': 'light', 'discovered': bool(addresses),
                'ha_entity_id': light['entity_id'] if light else bulb.get('entity_id'),
                'ha_state': light['state'] if light else None, 'ha_connected': ha_lights is not None,
                'addresses': addresses, 'last_known_ipv4': bulb.get('ipv4'),
                'note': None if 'name' in bulb else 'Names are placeholders until you assign rooms.'})
        ha_addresses = self.ha_addresses()
        for server, addresses in discovered.items():
            if addresses & ha_addresses:
                # Home Assistant's Matter Server advertises itself as a Matter node on
                # its own fabric. It is the controller, not a light.
                ipv4 = sorted(a for a in addresses & ha_addresses if '.' in a)
                result.append({'id': server, 'name': 'Matter Server', 'model': 'Home Assistant',
                    'role': 'matter-server', 'discovered': True, 'addresses': sorted(addresses),
                    'last_known_ipv4': ipv4[0] if ipv4 else None,
                    'note': "Home Assistant's Matter controller; not a light."})
                continue
            result.append({'id': server, 'name': 'Matter device', 'model': 'Unidentified',
                'role': 'unknown', 'discovered': True, 'addresses': sorted(addresses), 'last_known_ipv4': None,
                'note': 'Advertised on this network; not paired to this dashboard.'})
        return result

    def ha_addresses(self):
        """Addresses of the selected Home Assistant server (any advertised HA if none is selected)."""
        addresses = set()
        for service in self.services.values():
            if service['kind'] != 'homeassistant':
                continue
            if HA_MDNS_SERVER and service['server'].lower().rstrip('.') != HA_MDNS_SERVER:
                continue
            addresses.update(service['addresses'])
        return addresses

    def host(self):
        mem, disk = psutil.virtual_memory(), psutil.disk_usage(str(ROOT))
        interfaces = []
        stats = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            if name == 'lo' or not stats.get(name) or not stats[name].isup:
                continue
            ips = [a.address for a in addrs if a.family == socket.AF_INET]
            if ips:
                interfaces.append({'name': name, 'addresses': ips,
                    'type': 'Wi-Fi' if name.startswith(('wl', 'wifi')) else 'Ethernet' if name.startswith(('en', 'eth')) else 'Virtual'})
        return {'name': socket.gethostname(), 'cpu_percent': psutil.cpu_percent(),
            'memory_percent': mem.percent, 'memory_used_gb': round(mem.used/1024**3, 1),
            'memory_total_gb': round(mem.total/1024**3, 1), 'disk_percent': disk.percent,
            'disk_free_gb': round(disk.free/1024**3), 'uptime_seconds': round(time.time()-psutil.boot_time()),
            'interfaces': interfaces}

    async def sample(self):
        start = time.monotonic()
        gateway, internet, dns, ha = await asyncio.gather(
            self.http_probe(CONFIG['gateway_url']),
            self.http_probe('https://www.gstatic.com/generate_204', 204), self.dns_probe(), self.ha_states())
        checks = self.debounce({'gateway': gateway, 'internet': internet, 'dns': dns})
        point = {'time': now(), 'ok': all(x['ok'] for x in checks.values()),
                 'latency_ms': internet['latency_ms']}
        self.history.append(point)
        self.last = checks
        self.snapshot = {'home_name': CONFIG.get('home_name', 'Home'), 'updated_at': now(),
            'started_at': datetime.fromtimestamp(self.started, timezone.utc).isoformat(),
            'checks': checks, 'host': self.host(), 'homeassistant': ha,
            'devices': self.devices(ha['lights'] if ha['connected'] else None), 'discovery_error': self.discovery_error,
            'gateway_url': CONFIG['gateway_url'],
            'history': list(self.history), 'events': list(self.events),
            'interval_seconds': max(5, CONFIG.get('probe_interval_seconds', 10)),
            'collection_seconds': round(time.monotonic() - start, 3)}
        self.collected_at = time.time()

    def fresh_snapshot(self):
        """The latest snapshot, or None if there isn't one or collection has stalled."""
        if not self.snapshot:
            return None
        age = time.time() - datetime.fromisoformat(self.snapshot['updated_at']).timestamp()
        return self.snapshot if age <= max(5, CONFIG.get('probe_interval_seconds', 10)) * 3 else None

    def debounce(self, raw):
        """Turn raw probe results into reported ones; record events on reported changes."""
        checks, changed = {}, False
        for key, probe in raw.items():
            if probe['ok']:
                self.misses[key] = 0
                checks[key] = probe
            else:
                misses = self.misses[key] = self.misses.get(key, 0) + 1
                record_miss(key, probe, misses)
                metrics.record_miss(key, probe['detail'])
                if misses < FAILS_BEFORE_ALERT and self.reported.get(key, True):
                    checks[key] = {**probe, 'ok': True, 'retrying': True,
                                   'detail': f"{probe['detail']}, retrying ({misses}/{FAILS_BEFORE_ALERT})"}
                else:
                    checks[key] = {**probe, 'misses': misses}
            ok, previous = checks[key]['ok'], self.reported.get(key)
            if previous is not None and ok != previous:
                event = {'time': now(), 'name': key.title(), 'ok': ok}
                if ok:
                    since = self.down_since.pop(key, None)
                    if since:
                        metrics.OUTAGE_SECONDS.labels(key).inc(max(0, time.time() - since))
                    event['message'] = 'Connection restored' + (
                        f' after {describe_duration(time.time() - since)}' if since else '')
                else:
                    metrics.OUTAGES.labels(key).inc()
                    self.down_since[key] = time.time() - (misses - 1) * max(5, CONFIG.get('probe_interval_seconds', 10))
                    event['message'] = f"Check failed: {probe['detail']} ({misses} misses in a row)"
                    event['reason'] = probe['detail']
                self.events.appendleft(event)
                changed = True
            self.reported[key] = ok
        if changed:
            save_events(self.events)
        return checks

    async def run(self):
        while True:
            try:
                await self.sample()
            except Exception:
                # An unexpected collection failure must not leave a green stale snapshot.
                log('Status collection failed:\n' + traceback.format_exc())
                self.snapshot = None
                metrics.COLLECTION_FAILURES.inc()
            await asyncio.sleep(max(5, CONFIG.get('probe_interval_seconds', 10)))

monitor = Monitor()

@asynccontextmanager
async def lifespan(app):
    monitor.client = httpx.AsyncClient(timeout=4, follow_redirects=False, trust_env=False)
    psutil.cpu_percent()
    try:
        monitor.azc = AsyncZeroconf(ip_version=IPVersion.All)
        monitor.browser = AsyncServiceBrowser(monitor.azc.zeroconf, SERVICES, handlers=[monitor.service_changed])
        mdns_name = os.environ.get('DASHBOARD_MDNS_NAME', '')
        advertise_address = os.environ.get('DASHBOARD_ADVERTISE_IPV4', '')
        if mdns_name and advertise_address:
            if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', mdns_name):
                raise ValueError('DASHBOARD_MDNS_NAME must be a valid hostname label.')
            address = ipaddress.IPv4Address(advertise_address)
            if not address.is_private:
                raise ValueError('Only private LAN addresses can be advertised.')
            monitor.advertisement = ServiceInfo('_http._tcp.local.',
                f'{mdns_name} dashboard._http._tcp.local.', addresses=[address.packed],
                port=int(os.environ.get('DASHBOARD_PORT', '8090')),
                properties={'path': '/'}, server=mdns_name + '.local.')
            await monitor.azc.async_register_service(monitor.advertisement)
    except (OSError, NonUniqueNameException):
        monitor.discovery_error = 'Multicast discovery is unavailable on this host.'
    task = asyncio.create_task(monitor.run())
    yield
    task.cancel()
    await asyncio.gather(task, *monitor.resolving, return_exceptions=True)
    if monitor.browser:
        await monitor.browser.async_cancel()
    if monitor.azc:
        if monitor.advertisement:
            await monitor.azc.async_unregister_service(monitor.advertisement)
        await monitor.azc.async_close()
    await monitor.client.aclose()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

@app.middleware('http')
async def local_boundary(request: Request, call_next):
    # Prevent DNS rebinding and browser cross-origin commands to a loopback service.
    host = request.url.hostname or ''
    allowed = {'127.0.0.1', 'localhost', '::1'} | set(filter(None, os.environ.get('DASHBOARD_ALLOWED_HOSTS', '').split(',')))
    if host not in allowed:
        return JSONResponse({'detail': 'Host not allowed'}, status_code=403)
    if request.method not in ('GET', 'HEAD'):
        origin = request.headers.get('origin')
        if origin and origin.rstrip('/') != str(request.base_url).rstrip('/'):
            return JSONResponse({'detail': 'Origin not allowed'}, status_code=403)
        if request.headers.get('x-dashboard-request') != '1':
            return JSONResponse({'detail': 'Dashboard request header required'}, status_code=403)
    response = await call_next(request)
    if request.method == 'POST':
        metrics.record_command(request.url.path, response.status_code)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'same-origin'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response

@app.get('/api/health')
async def health():
    return {'status': 'ok', 'collector_ready': monitor.snapshot is not None}

@app.get('/api/status')
async def status():
    if not monitor.snapshot:
        raise HTTPException(503, 'Collecting network status. Try again shortly.')
    snapshot = monitor.fresh_snapshot()
    if not snapshot:
        raise HTTPException(503, 'Status collection is stale.')
    return snapshot

@app.get('/metrics')
async def prometheus_metrics():
    return Response(metrics.render(monitor.fresh_snapshot(), monitor.collected_at), media_type=metrics.CONTENT_TYPE)

class LightCommand(BaseModel):
    entity_id: str = Field(pattern=r'^light\.[a-z0-9_]+$')
    action: str = Field(pattern=r'^(turn_on|turn_off)$')
    brightness_pct: int | None = Field(default=None, ge=1, le=100)
    rgb_color: tuple[int, int, int] | None = None
    color_temp_kelvin: int | None = Field(default=None, ge=1000, le=10000)

class SceneCommand(BaseModel):
    scene_id: str = Field(pattern=r'^[a-z][a-z0-9_]{0,40}$')

@app.post('/api/scenes')
async def activate_scene(command: SceneCommand):
    if command.scene_id not in BY_KEY:
        raise HTTPException(404, 'Scene not found.')
    ha = await monitor.ha_states()
    if not ha['connected']:
        raise HTTPException(409, 'Connect Home Assistant before activating scenes.')
    scene = next((s for s in ha.get('scenes', []) if s['key'] == command.scene_id and s['available']), None)
    if not scene:
        raise HTTPException(409, 'This scene has not been saved in Home Assistant yet.')
    try:
        r = await monitor.client.post(monitor.ha_endpoint() + '/api/services/scene/turn_on',
            headers={'Authorization': f'Bearer {HA_TOKEN}'}, json={'entity_id': scene['entity_id']})
        r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(502, 'Home Assistant could not activate the scene.') from None
    await monitor.sample()
    return {'ok': True, 'name': scene['name']}

@app.post('/api/lights')
async def command_light(command: LightCommand):
    ha = await monitor.ha_states()
    if not ha['connected']:
        raise HTTPException(409, 'Connect Home Assistant before controlling lights.')
    if command.entity_id not in {x['entity_id'] for x in ha['lights']}:
        raise HTTPException(404, 'Light not found in Home Assistant.')
    payload = command.model_dump(exclude_none=True, exclude={'action'})
    if command.rgb_color and any(v < 0 or v > 255 for v in command.rgb_color):
        raise HTTPException(422, 'Color values must be between 0 and 255.')
    if command.rgb_color and command.color_temp_kelvin:
        raise HTTPException(422, 'Choose color or white temperature.')
    try:
        r = await monitor.client.post(monitor.ha_endpoint() + '/api/services/light/' + command.action,
            headers={'Authorization': f'Bearer {HA_TOKEN}'}, json=payload)
        r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(502, 'Home Assistant could not complete the command.') from None
    await monitor.sample()
    return {'ok': True}

class MusicCommand(BaseModel):
    entity_id: str = Field(pattern=r'^media_player\.[a-z0-9_]+$')
    action: str = Field(pattern=r'^(play|pause|stop|next|previous|volume|mute|unmute|station)$')
    volume_pct: int | None = Field(default=None, ge=0, le=100)
    station_id: str | None = Field(default=None, pattern=r'^[a-z][a-z0-9_]{0,40}$')

@app.get('/api/music')
async def music_status():
    # Read live rather than from the 10-second snapshot, so controls feel current.
    ha = await monitor.ha_states()
    return {'connected': ha['connected'], 'reason': ha['reason'],
            'players': ha.get('players', []), 'stations': music.public_stations()}

@app.post('/api/music')
async def command_music(command: MusicCommand):
    if command.action == 'volume' and command.volume_pct is None:
        raise HTTPException(422, 'Choose a volume.')
    if command.action == 'station' and command.station_id not in music.BY_KEY:
        raise HTTPException(404, 'Station not found.')
    ha = await monitor.ha_states()
    if not ha['connected']:
        raise HTTPException(409, 'Connect Home Assistant before playing music.')
    player = next((p for p in ha.get('players', []) if p['entity_id'] == command.entity_id), None)
    if not player:
        raise HTTPException(404, 'Speaker not found in Home Assistant.')
    if player['state'] == 'unavailable':
        raise HTTPException(409, 'This speaker is offline.')
    service, payload = music.service_call(command.action, command.entity_id, command.volume_pct, command.station_id)
    try:
        # HA looks the station up online before it answers, so allow more than the default 4 s.
        r = await monitor.client.post(monitor.ha_endpoint() + '/api/services/media_player/' + service,
            headers={'Authorization': f'Bearer {HA_TOKEN}'}, json=payload, timeout=20)
        r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(502, 'Home Assistant could not control the speaker.') from None
    return {'ok': True}

@app.get('/api/music/art/{entity_id}')
async def music_art(entity_id: str):
    """Pass artwork through from HA, so the browser never sees HA's address or token."""
    if not re.fullmatch(r'media_player\.[a-z0-9_]+', entity_id) or not HA_TOKEN:
        raise HTTPException(404, 'No artwork.')
    headers = {'Authorization': f'Bearer {HA_TOKEN}'}
    try:
        r = await monitor.client.get(f'{monitor.ha_endpoint()}/api/states/{entity_id}', headers=headers)
        r.raise_for_status()
        state = r.json()
        path = music.art_path(state) if music.is_speaker(state) else None
        if not path:
            raise HTTPException(404, 'No artwork.')
        image = await monitor.client.get(monitor.ha_endpoint() + path, headers=headers)
        image.raise_for_status()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(404, 'No artwork.') from None
    kind = image.headers.get('content-type', '').split(';')[0].strip().lower()
    if kind not in ('image/jpeg', 'image/png', 'image/webp', 'image/gif') or len(image.content) > 5_000_000:
        raise HTTPException(404, 'No artwork.')
    return Response(image.content, media_type=kind)

@app.get('/')
async def index():
    return FileResponse(ROOT / 'app/static/index.html')

app.mount('/static', StaticFiles(directory=ROOT / 'app/static'), name='static')
