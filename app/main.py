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
import time
from urllib.parse import urlparse, urlunparse

import httpx
import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from zeroconf import IPVersion, ServiceInfo, ServiceStateChange, NonUniqueNameException
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf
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
        self.events = deque(maxlen=30)
        self.services = {}
        self.discovery_error = None
        self.resolving = set()
        self.last = None
        self.snapshot = None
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
        try:
            r = await self.client.get(self.ha_endpoint() + '/api/states', headers={'Authorization': f'Bearer {HA_TOKEN}'})
            if r.status_code in (401, 403):
                return {'connected': False, 'reason': 'credentials', 'lights': [], 'url': HA_URL}
            r.raise_for_status()
            states = r.json()
            return {'connected': True, 'reason': None, 'lights': summarize_lights(states),
                    'scenes': summarize_scenes(states), 'url': HA_URL}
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

    def devices(self):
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
            result.append({'id': server, 'name': bulb.get('name', f'Bulb {index+1}'),
                'model': bulb.get('model', 'Matter device'), 'role': 'light', 'discovered': bool(addresses),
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
        gateway, internet, dns, ha = await asyncio.gather(
            self.http_probe(CONFIG['gateway_url']),
            self.http_probe('https://www.gstatic.com/generate_204', 204), self.dns_probe(), self.ha_states())
        checks = {'gateway': gateway, 'internet': internet, 'dns': dns}
        point = {'time': now(), 'ok': all(x['ok'] for x in checks.values()),
                 'latency_ms': internet['latency_ms']}
        self.history.append(point)
        if self.last:
            for key, val in checks.items():
                if val['ok'] != self.last[key]['ok']:
                    self.events.appendleft({'time': point['time'], 'name': key.title(),
                        'message': 'Connection restored' if val['ok'] else 'Check failed',
                        'ok': val['ok']})
        self.last = checks
        self.snapshot = {'home_name': CONFIG.get('home_name', 'Home'), 'updated_at': now(),
            'started_at': datetime.fromtimestamp(self.started, timezone.utc).isoformat(),
            'checks': checks, 'host': self.host(), 'homeassistant': ha,
            'devices': self.devices(), 'discovery_error': self.discovery_error,
            'gateway_url': CONFIG['gateway_url'],
            'history': list(self.history), 'events': list(self.events),
            'interval_seconds': max(5, CONFIG.get('probe_interval_seconds', 10))}

    async def run(self):
        while True:
            try:
                await self.sample()
            except Exception:
                # An unexpected collection failure must not leave a green stale snapshot.
                self.snapshot = None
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
    snapshot = dict(monitor.snapshot)
    age = time.time()-datetime.fromisoformat(snapshot['updated_at']).timestamp()
    if age > max(5, CONFIG.get('probe_interval_seconds', 10))*3:
        raise HTTPException(503, 'Status collection is stale.')
    return snapshot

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

@app.get('/')
async def index():
    return FileResponse(ROOT / 'app/static/index.html')

app.mount('/static', StaticFiles(directory=ROOT / 'app/static'), name='static')
