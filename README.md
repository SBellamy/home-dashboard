# Home dashboard

A local dashboard for my lights, home network, and the Linux box running it.

Built with Python, FastAPI, and a small HTML/CSS/JS frontend. Home Assistant handles light control; this app adds a focused interface and network monitoring.

## What works

- Gateway, HTTPS internet, and DNS checks every 10 seconds.
- CPU, memory, storage, uptime, and active network interfaces.
- Local Matter discovery, deduplicated across controllers.
- Connection-change history while the app runs.
- A dedicated Lights page with power, brightness, color, and white-temperature controls.
- Twenty persistent Home Assistant scenes, with Everyday / Colors / Color mixes filters. Overview shortcuts activate the same scenes.
- Responsive dark UI with clear unpaired, unavailable, and stale states.

The lights need pairing and a Home Assistant connection before controls work. Discovery alone doesn't reveal whether a light is on. Router Wi-Fi signal strength, complete connected-device inventory, and traffic usage are not live integrations yet.

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.json config.local.json
cp .env.example .env
chmod 600 .env
bash scripts/run.sh
```

Open <http://127.0.0.1:8090/>. Linux multicast access is needed for discovery; the network checks work independently of it.

Optional bulb entries in `config.local.json`:

```json
{"name":"Desk lamp","model":"Matter bulb","hostname":"example.local","ipv4":"10.0.0.100"}
```

`ipv4` is a manually recorded address, clearly labeled as last known. Matter discovery uses current advertisements. Keep real device addresses and room names in the ignored local config.

## Docker

Create the two local config files as above, then:

```bash
docker compose up -d --build
docker compose logs --tail 30
```

The Linux host network is needed for multicast discovery. The web server binds to loopback, runs as a non-root user with dropped capabilities, and has no Docker socket or router credentials. Docker starts it again after reboot.

The Mini metrics use host-visible `/proc` and network interfaces. The disk reading is for the filesystem containing the app. This is a Linux host deployment, not portable host monitoring across Docker Desktop's VM boundary.

Stop with `docker compose down`. Local config and Home Assistant's VM disk remain intact.

## Connect Home Assistant

1. Set up [Home Assistant OS in a KVM VM](https://www.home-assistant.io/installation/linux/). See [VM setup](docs/home-assistant.md).
2. In the iPhone Companion app, share each bulb from Apple Home using the [existing Matter device flow](https://www.home-assistant.io/integrations/matter/#sharing-a-device-from-another-platform-with-home-assistant).
3. Create a long-lived token in your Home Assistant profile. Put its URL and token in the ignored `.env` as `HA_URL` and `HA_TOKEN`. The token stays on the backend; don't paste it into Git or chat.
4. Restart the dashboard (`docker compose up -d --force-recreate` for Docker). Lights then come from Home Assistant, with their actual entity names and state.

Docker doesn't include the host's `.local` name resolver. For a local HTTP Home Assistant URL, optionally set `HA_MDNS_SERVER` to the exact server hostname advertised by that instance's `_home-assistant._tcp` record. The backend then follows that selected server's private IPv4 address and advertised port. It never chooses another instance automatically. HTTPS keeps the original hostname so TLS verification stays intact. Alternatively use a reserved LAN IP in `HA_URL`.

## Lighting scenes

After pairing your bulbs, run `.venv/bin/python scripts/install-scenes.py` from the Mini. It saves the starter library through Home Assistant's scene-editor API into its persistent `scenes.yaml`; it does not activate the lights. Existing scene IDs are kept so later edits in Home Assistant aren't overwritten. The installer's intended target list is recorded in ignored `data/scene-install.json`.

Scenes include Evening, Focus, Reading, Daylight, Cozy, Movie night, Nightlight, Unwind, Green, Forest, Blue, Purple, Pink, Red, Amber, Party, Sunset, Ocean, Aurora, and Cyberpunk.

The app activates the resulting native scene entity with `scene.turn_on`. Party and the other mixes set different fixed colors across the bulbs. There is no flashing loop. Scenes are available to Home Assistant dashboards and automations and remain after dashboard restarts. You can edit them in Home Assistant's scene editor. The app matches their stable configuration IDs, so entity-name collisions don't select the wrong scene. “Last used” shows the native activation timestamp, not a claim that the lights still match the scene.

## Checks

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node --check app/static/app.js
```

Tests cover command restrictions, cross-origin requests and DNS rebinding, stale readings, duplicate Matter advertisements, privacy of API responses, and internet checks returning unexpected content. Live checks and browser review are separate from these mocked integration tests.

## Boundaries and next steps

- Bound to this computer by default. This home's local configuration enables LAN access at `http://ratnest.local:8090/` using multicast DNS. There is no dashboard login yet; use a trusted home LAN and don't port-forward it. Add authentication/TLS before broader access.
- The local hostname is announced by the running dashboard. Devices must support mDNS and be on the same LAN; guest Wi-Fi or isolated/VLAN networks may not resolve it. The advertised Mini address should be reserved in DHCP before relying on it long term.
- Network history is in memory, bounded to 360 samples. No invented 24-hour uptime numbers.
- Internet checks make a small HTTPS request to Google's connectivity endpoint; DNS checks resolve `example.com`.
- The gateway check only verifies its HTTP response. It doesn't scrape or store an admin login.
- mDNS is discovery, not a device inventory or a reliable presence/security system.
- HA tokens are currently loaded at startup. Rotate/revoke in Home Assistant and restart after editing `.env`.
- Next: pair the bulbs, assign names/rooms, add persistent network history, then choose a supported router integration for traffic/device data.

Home Assistant's [REST API](https://developers.home-assistant.io/docs/api/rest/) provides current state and service calls. This first version polls; an event subscription is a later improvement.
