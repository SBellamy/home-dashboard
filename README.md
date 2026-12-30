# Home dashboard

A local dashboard for my lights, home network, and the Linux box running it.

Built with Python, FastAPI, and a small HTML/CSS/JS frontend. Home Assistant handles light control; this app adds a focused interface and network monitoring.

## What works

- Gateway, HTTPS internet, and DNS checks every 10 seconds.
- CPU, memory, storage, uptime, and active network interfaces.
- Local Matter discovery, deduplicated across controllers, showing whether Home Assistant can control each bulb.
- Connection-change history that survives restarts.
- A dedicated Lights page with power, brightness, color, and white-temperature controls.
- Twenty persistent Home Assistant scenes, with Everyday / Colors / Color mixes filters. Overview shortcuts activate the same scenes.
- A Music page for speakers in Home Assistant: now playing with artwork, play/pause, skip, stop, volume, and a few radio stations.
- Responsive dark UI with clear unpaired, unavailable, and stale states.

The lights need pairing and a Home Assistant connection before controls work. Discovery alone doesn't reveal whether a light is on. Router Wi-Fi signal strength, complete connected-device inventory, and traffic usage are not live integrations yet.

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.json config.local.json
cp .env.example .env
chmod 600 .env
mkdir -p data/dashboard
bash scripts/run.sh
```

Open <http://127.0.0.1:8090/>. Linux multicast access is needed for discovery; the network checks work independently of it.

Optional bulb entries in `config.local.json`:

```json
{"name":"Desk lamp","model":"Matter bulb","hostname":"example.local","ipv4":"10.0.0.100","entity_id":"light.desk_lamp"}
```

`entity_id` links the bulb to its Home Assistant light; without it, the names must match. `ipv4` is a manually recorded address, clearly labeled as last known. Matter discovery uses current advertisements. Keep real device addresses and room names in the ignored local config.

## Docker

Create the two local config files and `data/dashboard/` as above, then start it. If the folder is missing, Docker creates it as root and the dashboard can't write to it.

```bash
docker compose up -d --build
docker compose logs --tail 30
```

The Linux host network is needed for multicast discovery. The web server binds to loopback by default, runs as a non-root user with dropped capabilities, and has no Docker socket or router credentials. Docker starts it again after reboot.

The Mini metrics use host-visible `/proc` and network interfaces. The disk reading is for the filesystem containing the app. This is a Linux host deployment, not portable host monitoring across Docker Desktop's VM boundary.

Stop with `docker compose down`. Local config and Home Assistant's VM disk remain intact.

### LAN address without a port

On this Mini, run `docker compose -f compose.yaml -f compose.lan.yaml up -d` to add Caddy on port 80. Open <http://ratnest.local/>. The proxy binds only to loopback and the Mini's configured LAN IPv4 address, preserves the dashboard's host/origin checks, and restarts with Docker. To use this setup on another machine, first set `DASHBOARD_MDNS_NAME=ratnest` and `DASHBOARD_ADVERTISE_IPV4` in `.env`, and add `ratnest.local` to `DASHBOARD_ALLOWED_HOSTS`. Port 80 must be free.

HTTPS is deferred. A `.local` name needs a locally trusted certificate; Let's Encrypt would need a domain we own. The dashboard remains LAN-only. To remove the proxy, run `docker compose -f compose.yaml -f compose.lan.yaml stop proxy` and `docker compose -f compose.yaml -f compose.lan.yaml rm -f proxy`; the original port 8090 still works.

## Connect Home Assistant

1. Set up [Home Assistant OS in a KVM VM](https://www.home-assistant.io/installation/linux/). See [VM setup](docs/home-assistant.md), which also covers autostart, clean shutdown and backups.
2. In the iPhone Companion app, share each bulb from Apple Home using the [existing Matter device flow](https://www.home-assistant.io/integrations/matter/#sharing-a-device-from-another-platform-with-home-assistant).
3. Create a long-lived token in your Home Assistant profile. Put its URL and token in the ignored `.env` as `HA_URL` and `HA_TOKEN`. The token stays on the backend; don't paste it into Git or chat.
4. Restart the dashboard (`docker compose up -d --force-recreate` for Docker). Lights then come from Home Assistant, with their actual entity names and state.

Docker doesn't include the host's `.local` name resolver. For a local HTTP Home Assistant URL, optionally set `HA_MDNS_SERVER` to the exact server hostname advertised by that instance's `_home-assistant._tcp` record. The backend then follows that selected server's private IPv4 address and advertised port. It never chooses another instance automatically. HTTPS keeps the original hostname so TLS verification stays intact. If Home Assistant runs in the VM on this machine, use its reserved LAN IP in `HA_URL` instead; clean shutdown depends on it.

## Lighting scenes

After pairing your bulbs, run `.venv/bin/python scripts/install-scenes.py` from the Mini. It saves the starter library through Home Assistant's scene-editor API into its persistent `scenes.yaml`; it does not activate the lights. Existing scene IDs are kept so later edits in Home Assistant aren't overwritten. The installer's intended target list is recorded in ignored `data/scene-install.json`.

Scenes include Evening, Focus, Reading, Daylight, Cozy, Movie night, Nightlight, Unwind, Green, Forest, Blue, Purple, Pink, Red, Amber, Party, Sunset, Ocean, Aurora, and Cyberpunk.

The app activates the resulting native scene entity with `scene.turn_on`. Party and the other mixes set different fixed colors across the bulbs. There is no flashing loop. Scenes are available to Home Assistant dashboards and automations and remain after dashboard restarts. You can edit them in Home Assistant's scene editor. The app matches their stable configuration IDs, so entity-name collisions don't select the wrong scene. “Last used” shows the native activation timestamp, not a claim that the lights still match the scene.

## Music

Add the Google Cast integration in Home Assistant (Settings > Devices & services). Any media player it reports as a speaker appears on the Music page; Cast TVs are left out.

Spotify starts from the Spotify app (devices icon) or by voice, after linking Spotify in the Google Home app. The page then shows the track and controls it. It can't browse Spotify playlists; that would need Home Assistant's separate Spotify integration. Volume is unknown while a Cast speaker is idle, so the slider stays off until something plays.

Radio stations are listed in `app/music.py` by Radio Browser ID and play through Home Assistant's Radio Browser integration. Artwork passes through the dashboard, so Home Assistant's address and token stay on the backend.

## Voice control for the lights

Google Home controls the lights through Home Assistant, using the third-party [Home-Assistant-Matter-Hub](https://github.com/RiDDiX/home-assistant-matter-hub) add-on. Its bridge lists the four lights and 20 scenes by exact entity ID, so a new light or scene must be added to the bridge in the add-on's page before Google sees it. Pair it by adding a Matter device in the Google Home app with the code shown there.

Scenes appear as switches: say "turn on Cyberpunk". Google knows two by other names: Nightlight is "Night mode" and Daylight is "Daytime". Keep "light" out of scene names in the bridge, or "turn on the lights" can run them too. Say "the lights" rather than "everything", because "turn on everything" could run every scene. Voice control needs the Mini and Home Assistant running.

The add-on has full Home Assistant API access. Keep its automatic updates and local access off, and don't add plugins. To remove voice control, uninstall the add-on; nothing else depends on it.

## Connection checks and history

The gateway, internet and DNS checks run every `probe_interval_seconds`. A check is reported as failed only after `failures_before_alert` misses in a row (default 3). Until then the card shows "Retrying" with the reason. Failure events record why the check failed (timed out, refused, HTTP status) and how long the outage lasted. They are saved to `data/dashboard/events.json`, so a restart keeps them. Every individual miss, including ones below the threshold, is appended to `data/dashboard/probe-misses.jsonl`, which rotates at about 1 MB. Use that file to line up short blips with router or Wi-Fi logs.

## History in Prometheus and Grafana

Optional. The dashboard page keeps about an hour of response times. This keeps up to a year of readings and graphs them in Grafana.

```bash
bash scripts/prepare-metrics.sh
docker compose -f compose.yaml -f compose.lan.yaml -f compose.metrics.yaml up -d --build
```

If the LAN proxy was already running, recreate it so it reads the new `Caddyfile`; until then `/grafana/` returns 404:

```bash
docker compose -f compose.yaml -f compose.lan.yaml -f compose.metrics.yaml up -d --force-recreate proxy
```

Open <http://ratnest.local/grafana/> and sign in as `admin` with the password in `data/metrics/grafana-admin-password`. That file only sets the first password; change it later in your Grafana profile. The dashboard links to it from the sidebar and the Network, Lights and Mini sections; the links appear only at `ratnest.local` and while Grafana is running. Without the LAN proxy, use <http://127.0.0.1:3000/grafana/> on the Mini.

- **Network:** response times, missed checks, outages, and misses by minute of the hour and hour of the day, which shows failures that happen on a schedule.
- **Lights and music:** brightness and color of each bulb over time with scene changes marked, hours on, scenes used, speaker state, and bulb connections.
- **Mini:** CPU, memory, swap, disk, temperatures, network traffic, and the dashboard app's own health.

The app publishes its readings at `/metrics` (`app/metrics.py`), and node_exporter adds the Mini's. Prometheus reads both every 10 seconds and keeps a year or 10 GB, whichever comes first, in `data/metrics/prometheus`. Unknown values are left out rather than stored as 0, so a gap means "no reading".

Prometheus, node_exporter and Grafana listen on loopback only; Caddy passes `/grafana/` through. Prometheus has its own login, so a website open in a browser on the Mini can't read the history: user `grafana`, password in `data/metrics/prometheus-password`. Grafana uses it automatically. `/metrics` has the same kind of current readings as the dashboard page, so anyone on the LAN can read it. The history shows when people are home, so keep it on this network. Song titles are not stored. Grafana's usage reports, update checks and external snapshots are off.

Dashboards are the JSON files in `monitoring/grafana/dashboards`; Grafana picks up edits to them within seconds. To change one in Grafana, save a copy, or export its JSON over the file.

To stop only the history, run `docker compose -f compose.yaml -f compose.lan.yaml -f compose.metrics.yaml stop grafana prometheus node-exporter`. The readings stay in `data/metrics`.

## Checks

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node --check app/static/app.js
```

Tests cover command restrictions, cross-origin requests and DNS rebinding, stale readings, duplicate Matter advertisements, privacy of API responses, internet checks returning unexpected content, outage history, scenes, and music controls. Live checks and browser review are separate from these mocked integration tests.

## Boundaries and next steps

- Bound to this computer by default. This home's local configuration enables LAN access at `http://ratnest.local/` through Caddy, with port 8090 still available. There is no dashboard login yet; use a trusted home LAN and don't port-forward it. Add authentication/TLS before broader access.
- The local hostname is announced by the running dashboard. Devices must support mDNS and be on the same LAN; guest Wi-Fi or isolated/VLAN networks may not resolve it. The advertised Mini address should be reserved in DHCP before relying on it long term.
- Response times are kept in memory, bounded to 360 samples (about an hour). Connection events are saved to disk. Longer history is in Grafana, if you run it. No invented 24-hour uptime numbers.
- Internet checks make a small HTTPS request to Google's connectivity endpoint; DNS checks resolve `example.com`.
- The gateway check only verifies its HTTP response. It doesn't scrape or store an admin login.
- mDNS is discovery, not a device inventory or a reliable presence/security system.
- HA tokens are currently loaded at startup. Rotate/revoke in Home Assistant and restart after editing `.env`.
- Next: a supported router integration for traffic/device data. The four bulbs are paired and named.

Home Assistant's [REST API](https://developers.home-assistant.io/docs/api/rest/) provides current state and service calls. This first version polls; an event subscription is a later improvement.

## Ideas for later

- More lights and a TV/desk LED strip.
- Fish tank: water temperature, heater cutoff, light schedule and phone alerts through Home Assistant, plus a dashboard card.
- Spotify playlists on the Music page, through Home Assistant's Spotify integration.
- Light + music routines: Evening, Party, morning, bedtime.
- Physical remote/button for scenes and All Off.
- Presence sensor for automatic lighting.
- Energy-monitoring plug to show the Mini's actual power use.
