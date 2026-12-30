"use strict";
const $ = (id) => document.getElementById(id);
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icon = (name) => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
let current = null,
  fetching = false,
  sending = false,
  toastTimer,
  sceneCategory = "All",
  music = null,
  musicFetching = false,
  musicBusy = false,
  musicPlayer = "",
  volumeHeld = false,
  stationsKey = "";
function text(id, value) {
  $(id).textContent = value;
}
function clock() {
  text(
    "clock",
    new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }),
  );
  text(
    "today",
    new Date().toLocaleDateString([], {
      weekday: "long",
      month: "short",
      day: "numeric",
    }),
  );
}
clock();
setInterval(clock, 1000);
function navigate() {
  const page = ["overview", "lights", "music", "network", "setup"].includes(
    location.hash.slice(1),
  )
    ? location.hash.slice(1)
    : "overview";
  document
    .querySelectorAll(".page")
    .forEach((el) => (el.hidden = el.id !== `page-${page}`));
  document.querySelectorAll("[data-page]").forEach((el) => {
    el.classList.toggle("active", el.dataset.page === page);
    if (el.dataset.page === page) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
  text(
    "page-label",
    page === "setup" ? "Connections" : page[0].toUpperCase() + page.slice(1),
  );
  if (page === "music") refreshMusic();
}
window.addEventListener("hashchange", navigate);
navigate();
function toast(message) {
  clearTimeout(toastTimer);
  text("toast", message);
  $("toast").hidden = false;
  toastTimer = setTimeout(() => ($("toast").hidden = true), 6000);
}
function duration(seconds) {
  const days = Math.floor(seconds / 86400),
    hours = Math.floor((seconds % 86400) / 3600);
  return days
    ? `${days}d ${hours}h`
    : `${hours}h ${Math.floor((seconds % 3600) / 60)}m`;
}
function probeHTML(key, probe) {
  const names = { gateway: "Gateway", internet: "Internet", dns: "DNS" };
  return `<div class="probe">${icon(key === "gateway" ? "network" : key === "internet" ? "globe" : "server")}<div><strong>${names[key]}</strong><small>${escapeHTML(probe.detail)}</small></div><span class="probe-result ${probe.ok ? "" : "failed"}">${probe.ok ? (probe.retrying ? "Retrying" : `${probe.latency_ms} ms`) : "Check failed"}</span></div>`;
}
function lightsHTML(data) {
  const ha = data.homeassistant;
  if (ha.connected && ha.lights.length)
    return ha.lights
      .map((light) => {
        const available = !["unavailable", "unknown"].includes(light.state),
          on = light.state === "on",
          pct = Math.round(((light.brightness ?? 255) / 255) * 100),
          color = light.rgb_color
            ? "#" +
              light.rgb_color
                .map((x) => x.toString(16).padStart(2, "0"))
                .join("")
            : "#9ee3ba";
        const modes = light.supported_color_modes || [],
          rgb = modes.some((m) =>
            ["rgb", "rgbw", "rgbww", "hs", "xy"].includes(m),
          ),
          dim = modes.some((m) => m !== "onoff");
        return `<article class="light-card ${on ? "is-on" : ""}" data-entity="${escapeHTML(light.entity_id)}"><div class="light-card-top"><span class="bulb-icon">${icon("bulb")}</span><button class="power-button" data-toggle="${on ? "turn_off" : "turn_on"}" aria-label="Turn ${on ? "off" : "on"} ${escapeHTML(light.name)}" ${available ? "" : "disabled"}>${icon("power")}</button></div><h3>${escapeHTML(light.name)}</h3><p class="light-status">${available ? (on ? "On" : "Off") : "Unavailable"}</p><div class="light-controls">${dim ? `<input type="range" min="1" max="100" value="${Math.max(1, pct)}" data-brightness aria-label="Brightness for ${escapeHTML(light.name)}" ${available ? "" : "disabled"}><span class="brightness-label">${pct}%</span>` : ""}${rgb ? `<label>Color <input type="color" value="${color}" data-color aria-label="Color for ${escapeHTML(light.name)}" ${available ? "" : "disabled"}></label>` : ""}${modes.includes("color_temp") ? `<label>White <input type="range" min="${light.min_color_temp_kelvin}" max="${light.max_color_temp_kelvin}" value="${Math.max(light.min_color_temp_kelvin, Math.min(light.max_color_temp_kelvin, light.color_temp_kelvin || 2700))}" data-temperature aria-label="White temperature for ${escapeHTML(light.name)}" ${available ? "" : "disabled"}></label>` : ""}</div></article>`;
      })
      .join("");
  if (ha.connected)
    return '<div class="empty-card">Home Assistant is connected. Share your bulbs from Apple Home to see them here.</div>';
  const knownLights = data.devices.filter((d) =>
    d.role ? d.role === "light" : d.model !== "Unidentified",
  );
  if (!knownLights.length)
    return '<div class="empty-card">Add your lights to Home Assistant to control them here. Discovered Matter devices are listed on the Network page.</div>';
  return knownLights
    .map(
      (d) =>
        `<article class="light-card"><div class="light-card-top"><span class="bulb-icon">${icon("bulb")}</span><button class="power-button" disabled aria-label="${escapeHTML(d.name)} needs pairing">${icon("power")}</button></div><h3>${escapeHTML(d.name)}</h3><p class="light-status">Pair to control</p><div class="light-meta">${d.discovered ? '<span class="dot"></span>Discovered on network' : "Waiting for discovery"}</div></article>`,
    )
    .join("");
}
function render(data) {
  current = data;
  text("brand-name", data.home_name);
  document.title = `${data.home_name} · Home`;
  const checks = data.checks,
    host = data.host,
    ha = data.homeassistant,
    allGood = Object.values(checks).every((p) => p.ok),
    count = data.devices.filter(
      (d) => d.discovered && d.role !== "matter-server",
    ).length;
  text("live-status", "Live");
  $("live-status").classList.remove("error");
  $("error-banner").hidden = true;
  text("internet-value", checks.internet.ok ? "Connected" : "Check failed");
  text(
    "internet-detail",
    checks.internet.ok
      ? `${checks.internet.latency_ms} ms response time`
      : "Internet endpoint did not respond",
  );
  text("device-value", count);
  text(
    "lights-value",
    ha.connected
      ? `${ha.lights.filter((x) => x.state === "on").length} on`
      : "Not paired",
  );
  text(
    "lights-detail",
    ha.connected
      ? `${ha.lights.length} lights in Home Assistant`
      : "Waiting for Home Assistant",
  );
  text("mini-value", `${Math.round(host.cpu_percent)}% CPU`);
  text(
    "mini-detail",
    `${host.memory_used_gb} / ${host.memory_total_gb} GB memory`,
  );
  text(
    "pulse-title",
    allGood ? "Connections look good" : "Something needs a look",
  );
  $("pulse-dot").classList.toggle("bad", !allGood);
  text(
    "chart-latency",
    checks.internet.latency_ms === null
      ? "No response"
      : `${checks.internet.latency_ms} ms`,
  );
  const points = data.history,
    vals = points.filter((p) => p.latency_ms !== null).map((p) => p.latency_ms),
    max = Math.max(...vals, 20) * 1.3;
  let segments = [],
    segment = [];
  points.forEach((p, i) => {
    if (p.latency_ms === null) {
      if (segment.length) segments.push(segment);
      segment = [];
    } else
      segment.push(
        `${points.length === 1 ? 200 : (i / (points.length - 1)) * 400},${100 - (p.latency_ms / max) * 85}`,
      );
  });
  if (segment.length) segments.push(segment);
  $("chart-line").setAttribute(
    "points",
    segments.length === 1 ? segments[0].join(" ") : "",
  );
  $("chart-area").setAttribute(
    "d",
    segments.map((s) => `M${s.join(" L")}`).join(" "),
  );
  if (segments.length > 1)
    $("chart-area").setAttribute("class", "chart-segments");
  else $("chart-area").setAttribute("class", "");
  text(
    "chart-since",
    `Since ${new Date(data.started_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`,
  );
  const probes = Object.entries(checks)
    .map(([k, v]) => probeHTML(k, v))
    .join("");
  $("probe-list").innerHTML = probes;
  $("network-probes").innerHTML = probes;
  if (!sending && !$("lights-grid").contains(document.activeElement))
    $("lights-grid").innerHTML = lightsHTML(data);
  renderLightsPage(data);
  const controllable =
    ha.connected &&
    ha.lights.some((x) => !["unavailable", "unknown"].includes(x.state));
  $("all-off").disabled = !controllable || sending;
  document
    .querySelectorAll("[data-preset]")
    .forEach(
      (b) =>
        (b.disabled =
          !controllable ||
          sending ||
          !ha.scenes?.some((s) => s.key === b.dataset.preset && s.available)),
    );
  $("pairing-note").hidden = ha.connected && ha.lights.length > 0;
  text(
    "lights-caption",
    ha.connected
      ? "Connected through Home Assistant."
      : "Discovered here. Pair once to take control.",
  );
  text("host-uptime", `Up ${duration(host.uptime_seconds)} · System metrics`);
  $("host-metrics").innerHTML = [
    [
      "CPU",
      host.cpu_percent,
      `${Math.round(host.cpu_percent)}%`,
      "Current system load",
    ],
    [
      "Memory",
      host.memory_percent,
      `${host.memory_percent}%`,
      `${host.memory_used_gb} GB of ${host.memory_total_gb} GB`,
    ],
    [
      "Storage",
      host.disk_percent,
      `${host.disk_percent}%`,
      `${host.disk_free_gb} GB free`,
    ],
  ]
    .map(
      ([label, value, strong, detail]) =>
        `<div class="host-metric"><div class="metric-label"><span>${label}</span><strong>${strong}</strong></div><div class="meter"><span data-meter="${Number(value)}"></span></div><p>${detail}</p></div>`,
    )
    .join("");
  document
    .querySelectorAll("[data-meter]")
    .forEach((el) => el.style.setProperty("--value", `${el.dataset.meter}%`));
  $("interfaces").innerHTML =
    host.interfaces
      .map(
        (i) =>
          `<div class="interface"><span>${escapeHTML(i.name)} · ${escapeHTML(i.type)}</span><span>${escapeHTML(i.addresses.join(", "))}</span></div>`,
      )
      .join("") ||
    '<p class="panel-description">No active network interfaces found.</p>';
  $("events").innerHTML = data.events.length
    ? data.events
        .map(
          (e) =>
            `<div class="event">${escapeHTML(e.name)} · ${escapeHTML(e.message)}<small>${new Date(e.time).toLocaleString()}</small></div>`,
        )
        .join("")
    : '<div class="empty-card">No connection changes recorded yet. Brief misses are retried before they count.</div>';
  const haCell = (d) => {
    if (d.role === "matter-server") return '<span class="ha-ok">Controller</span>';
    if (d.role !== "light") return "—";
    if (!d.ha_connected) return '<span class="ha-bad">HA offline</span>';
    if (!d.ha_state) return '<span class="ha-bad">Not in HA</span>';
    if (d.ha_state === "unavailable") return '<span class="ha-bad">Unavailable</span>';
    return `<span class="ha-ok">Controllable</span><small>${escapeHTML(d.ha_state === "on" ? "On" : d.ha_state === "off" ? "Off" : d.ha_state)}</small>`;
  };
  $("device-table").innerHTML =
    data.devices
      .map(
        (d) =>
          `<tr><td>${escapeHTML(d.name)}<small>${escapeHTML(d.model)}</small></td><td>${d.role === "matter-server" ? "Controller · Advertising" : d.discovered ? "Advertising" : "Not seen"}</td><td>${haCell(d)}</td><td>${escapeHTML(d.last_known_ipv4 || "—")}</td><td>${escapeHTML(d.id)}</td></tr>`,
      )
      .join("") ||
    '<tr><td colspan="5">Waiting for Matter discovery.</td></tr>';
  text("discovery-count", `${count} DISCOVERED`);
  text(
    "ha-status",
    ha.connected
      ? "Connected"
      : ha.reason === "credentials"
        ? "Access token needs attention"
        : ha.reason === "unreachable"
          ? "Home Assistant is unreachable"
          : "Not connected yet",
  );
  const router = new URL(data.gateway_url);
  if (["http:", "https:"].includes(router.protocol))
    $("router-link").href = router.href;
  text(
    "last-updated",
    `Updated ${new Date(data.updated_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" })} · Checks every ${data.interval_seconds}s`,
  );
}
async function refresh() {
  if (fetching) return;
  fetching = true;
  try {
    const r = await fetch("/api/status", { cache: "no-store" });
    if (!r.ok) throw new Error("Waiting for fresh status");
    render(await r.json());
  } catch {
    const stale = !!current;
    text("live-status", stale ? "Stale" : "Connecting");
    $("live-status").classList.add("error");
    text(
      "error-banner",
      stale
        ? "Status updates paused. The values below are from the last successful check."
        : "Collecting the first network checks…",
    );
    $("error-banner").hidden = false;
    if (stale) {
      $("all-off").disabled = true;
      document
        .querySelectorAll(
          "#lights-grid button, #lights-grid input, #full-lights-grid button, #full-lights-grid input, [data-preset], [data-scene], #lights-on, #lights-off",
        )
        .forEach((el) => (el.disabled = true));
    }
  } finally {
    fetching = false;
  }
}
async function command(payload) {
  const r = await fetch("/api/lights", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Dashboard-Request": "1" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) {
    let message = "Could not change the light.";
    try {
      const data = await r.json();
      if (typeof data.detail === "string") message = data.detail;
    } catch {}
    throw new Error(message);
  }
}
async function sendAll(jobs, message) {
  if (sending || !current) return;
  sending = true;
  try {
    const results = await Promise.allSettled(jobs.map(command));
    const failed = results.filter((r) => r.status === "rejected");
    toast(
      failed.length
        ? `${failed.length} command(s) failed. ${failed[0].reason.message}`
        : message,
    );
  } finally {
    sending = false;
    await refresh();
  }
}
function bindLightControls(grid) {
  grid.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-toggle]");
    if (!btn || btn.disabled) return;
    sendAll(
      [
        {
          entity_id: btn.closest("[data-entity]").dataset.entity,
          action: btn.dataset.toggle,
        },
      ],
      "Light updated.",
    );
  });
  grid.addEventListener("input", (e) => {
    if (e.target.matches("[data-brightness]"))
      e.target.nextElementSibling.textContent = `${e.target.value}%`;
  });
  grid.addEventListener("change", (e) => {
    const input = e.target,
      card = input.closest("[data-entity]");
    if (!card) return;
    const payload = { entity_id: card.dataset.entity, action: "turn_on" };
    if (input.matches("[data-brightness]"))
      payload.brightness_pct = Number(input.value);
    else if (input.matches("[data-color]"))
      payload.rgb_color = [1, 3, 5].map((i) =>
        parseInt(input.value.slice(i, i + 2), 16),
      );
    else if (input.matches("[data-temperature]"))
      payload.color_temp_kelvin = Number(input.value);
    else return;
    sendAll([payload], "Light updated.");
  });
}
bindLightControls($("lights-grid"));
bindLightControls($("full-lights-grid"));
function allLights(action) {
  if (!current) return;
  sendAll(
    current.homeassistant.lights
      .filter((l) => !["unavailable", "unknown"].includes(l.state))
      .map((l) => ({ entity_id: l.entity_id, action })),
    action === "turn_on" ? "Lights on." : "Lights off.",
  );
}
$("all-off").addEventListener("click", () => allLights("turn_off"));
$("lights-off").addEventListener("click", () => allLights("turn_off"));
$("lights-on").addEventListener("click", () => allLights("turn_on"));
function renderLightsPage(data, forceLibrary = false) {
  const ha = data.homeassistant,
    lights = ha.lights || [],
    scenes = ha.scenes || [];
  const available =
    ha.connected &&
    lights.some((l) => !["unavailable", "unknown"].includes(l.state));
  text(
    "full-lights-caption",
    ha.connected
      ? `${lights.length} lights connected. Make the room yours.`
      : "Connect Home Assistant to bring your lights here.",
  );
  text(
    "light-count",
    ha.connected
      ? `${lights.filter((l) => l.state === "on").length} OF ${lights.length} ON`
      : "NOT CONNECTED",
  );
  for (const id of ["lights-on", "lights-off"])
    $(id).disabled = !available || sending;
  if (!sending && !$("full-lights-grid").contains(document.activeElement))
    $("full-lights-grid").innerHTML = lightsHTML(data);
  const ready = scenes.filter((s) => s.available).length;
  text(
    "scene-library-status",
    ready
      ? "Saved in Home Assistant. Ready from here."
      : "The scene library needs a Home Assistant connection.",
  );
  text("scene-total", `${ready} scenes`);
  if (!forceLibrary && $("scene-library").contains(document.activeElement))
    return;
  const filtered = scenes.filter(
    (s) => sceneCategory === "All" || s.category === sceneCategory,
  );
  const latest = scenes
    .filter(
      (s) => s.last_activated && Number.isFinite(Date.parse(s.last_activated)),
    )
    .sort(
      (a, b) => Date.parse(b.last_activated) - Date.parse(a.last_activated),
    )[0];
  $("scene-library").innerHTML = filtered.length
    ? filtered
        .map(
          (scene) =>
            `<button class="scene-card" data-scene="${escapeHTML(scene.key)}" ${!scene.available || !available || sending ? "disabled" : ""} aria-label="Activate ${escapeHTML(scene.name)}"><span class="scene-art" data-palette="${escapeHTML(scene.colors.join(","))}" aria-hidden="true"><span class="scene-swatch-row">${scene.colors.map((c) => `<span data-swatch="${escapeHTML(c)}"></span>`).join("")}</span>${latest?.key === scene.key ? '<span class="last-used">Last used</span>' : ""}</span><span class="scene-card-copy"><strong>${escapeHTML(scene.name)}</strong><span>${escapeHTML(scene.description)}</span></span></button>`,
        )
        .join("")
    : '<div class="empty-card">Scenes will appear here when Home Assistant is connected.</div>';
  paintPalettes();
  document
    .querySelectorAll("[data-swatch]")
    .forEach((el) => (el.style.background = el.dataset.swatch));
}
function paintPalettes() {
  document.querySelectorAll("[data-palette]").forEach((el) => {
    const colors = el.dataset.palette.split(",");
    el.style.background = `linear-gradient(125deg, ${[colors[0], ...colors, colors.at(-1)].join(", ")})`;
  });
}
async function activateScene(key) {
  if (sending || !current) return;
  const scene = current.homeassistant.scenes?.find(
    (s) => s.key === key && s.available,
  );
  if (!scene) {
    toast("This scene isn't ready in Home Assistant yet.");
    return;
  }
  sending = true;
  document
    .querySelectorAll("[data-scene], [data-preset], #lights-on, #lights-off")
    .forEach((el) => (el.disabled = true));
  try {
    const response = await fetch("/api/scenes", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Dashboard-Request": "1",
      },
      body: JSON.stringify({ scene_id: key }),
    });
    const result = await response.json();
    if (!response.ok)
      throw new Error(
        typeof result.detail === "string"
          ? result.detail
          : "Could not activate the scene.",
      );
    toast(`${scene.name} set.`);
  } catch (error) {
    toast(error.message || "Could not activate the scene.");
  } finally {
    sending = false;
    await refresh();
    if (current) renderLightsPage(current, true);
  }
}
document
  .querySelectorAll("[data-preset]")
  .forEach((button) =>
    button.addEventListener("click", () =>
      activateScene(button.dataset.preset),
    ),
  );
$("scene-library").addEventListener("click", (e) => {
  const button = e.target.closest("[data-scene]");
  if (button && !button.disabled) activateScene(button.dataset.scene);
});
document.querySelectorAll("[data-category]").forEach((button) =>
  button.addEventListener("click", () => {
    sceneCategory = button.dataset.category;
    document.querySelectorAll("[data-category]").forEach((el) => {
      const selected = el === button;
      el.classList.toggle("selected", selected);
      el.setAttribute("aria-pressed", String(selected));
    });
    if (current) renderLightsPage(current, true);
  }),
);
function selectedPlayer() {
  const players = music?.players || [];
  return players.find((p) => p.entity_id === musicPlayer) || players[0] || null;
}
function renderMusic() {
  const players = music?.players || [],
    player = selectedPlayer(),
    online = !!player && player.state !== "unavailable",
    active = online && ["playing", "paused", "buffering"].includes(player.state),
    playing = active && player.state !== "paused",
    can = player?.can || {},
    select = $("music-player");
  text(
    "music-caption",
    !music?.connected
      ? "Connect Home Assistant to bring your speaker here."
      : player
        ? `${player.name}, connected through Home Assistant.`
        : "Add a speaker to Home Assistant to use it here.",
  );
  text("spotify-target", player?.name || "your speaker");
  select.hidden = players.length < 2;
  if (document.activeElement !== select)
    select.innerHTML = players
      .map(
        (p) =>
          `<option value="${escapeHTML(p.entity_id)}" ${p === player ? "selected" : ""}>${escapeHTML(p.name)}</option>`,
      )
      .join("");
  text(
    "now-state",
    !online
      ? "OFFLINE"
      : player.state === "buffering"
        ? "LOADING"
        : active
          ? player.state.toUpperCase()
          : "IDLE",
  );
  text("now-title", (active && (player.title || player.app)) || "Nothing playing");
  text(
    "now-detail",
    active
      ? [player.artist, player.album, player.title ? player.app : null]
          .filter(Boolean)
          .join(" · ")
      : online
        ? "Start something in Spotify, or ask the speaker."
        : "",
  );
  const image = $("now-image"),
    art = active ? player.art : null;
  if (!art) {
    image.hidden = true;
    image.removeAttribute("src");
  } else if (image.getAttribute("src") !== art) {
    image.hidden = true;
    image.src = art;
  }
  const play = $("now-play");
  play.dataset.music = playing ? "pause" : "play";
  play.setAttribute("aria-label", playing ? "Pause" : "Play");
  play.querySelector("use").setAttribute("href", playing ? "#pause" : "#play");
  play.disabled = musicBusy || !active || !(playing ? can.pause : can.play);
  const button = (action) =>
    document.querySelector(`.now-controls [data-music="${action}"]`);
  button("stop").disabled = musicBusy || !active || !can.stop;
  for (const action of ["previous", "next"]) {
    button(action).hidden = !active || !can[action];
    button(action).disabled = musicBusy;
  }
  // Home Assistant only knows a Cast speaker's volume while it is in use.
  const known = online && player.volume_pct !== null,
    mute = $("now-mute");
  mute.disabled = musicBusy || !known || !can.mute;
  mute.dataset.music = player?.muted ? "unmute" : "mute";
  mute.setAttribute("aria-label", player?.muted ? "Unmute" : "Mute");
  mute
    .querySelector("use")
    .setAttribute("href", player?.muted ? "#muted" : "#volume");
  $("now-level").disabled = !known || !can.volume;
  if (!volumeHeld) {
    $("now-level").value = known ? player.volume_pct : 0;
    text("now-level-label", known ? `${player.volume_pct}%` : "—");
  }
  // Redraw stations only when something changed, so keyboard focus survives polling.
  const stations = music?.stations || [],
    key = JSON.stringify([online, musicBusy, active && player.title, stations.length]);
  if (key === stationsKey) return;
  const focused = document.activeElement?.dataset?.station;
  stationsKey = key;
  $("stations").innerHTML = stations
    .map((s) => {
      const on = active && player.title === s.name;
      return `<button class="scene-card" data-station="${escapeHTML(s.key)}" aria-label="Play ${escapeHTML(s.name)}" ${online && !musicBusy ? "" : "disabled"}><span class="scene-art" data-palette="${escapeHTML(s.colors.join(","))}" aria-hidden="true">${on ? '<span class="last-used">On now</span>' : ""}</span><span class="scene-card-copy"><strong>${escapeHTML(s.name)}</strong><span>${escapeHTML(s.description)}</span></span></button>`;
    })
    .join("");
  paintPalettes();
  if (focused)
    document.querySelector(`[data-station="${CSS.escape(focused)}"]`)?.focus();
}
async function refreshMusic() {
  if (musicFetching) return;
  musicFetching = true;
  try {
    const r = await fetch("/api/music", { cache: "no-store" });
    if (!r.ok) throw new Error("Music status unavailable");
    music = await r.json();
  } catch {
    // Don't leave a stale "playing" card up when the dashboard can't be reached.
    music = { connected: false, players: [], stations: music?.stations || [] };
  } finally {
    musicFetching = false;
    renderMusic();
  }
}
async function musicCommand(action, extra = {}, message = "") {
  const player = selectedPlayer();
  if (musicBusy || !player) return;
  musicBusy = true;
  renderMusic();
  try {
    const r = await fetch("/api/music", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Dashboard-Request": "1",
      },
      body: JSON.stringify({ entity_id: player.entity_id, action, ...extra }),
    });
    if (!r.ok) {
      const data = await r.json().catch(() => ({}));
      throw new Error(
        typeof data.detail === "string"
          ? data.detail
          : "Could not control the speaker.",
      );
    }
    if (message) toast(message);
  } catch (error) {
    toast(error.message || "Could not control the speaker.");
  } finally {
    musicBusy = false;
    await refreshMusic();
    // The speaker reports its new state a moment after accepting a command.
    setTimeout(refreshMusic, 1200);
  }
}
$("page-music").addEventListener("click", (e) => {
  const control = e.target.closest("[data-music]"),
    card = e.target.closest("[data-station]");
  if (control && !control.disabled) musicCommand(control.dataset.music);
  else if (card && !card.disabled) {
    const picked = music.stations.find((s) => s.key === card.dataset.station);
    musicCommand("station", { station_id: picked.key }, `Playing ${picked.name}.`);
  }
});
$("now-level").addEventListener("input", (e) => {
  volumeHeld = true;
  text("now-level-label", `${e.target.value}%`);
});
$("now-level").addEventListener("change", async (e) => {
  await musicCommand("volume", { volume_pct: Number(e.target.value) });
  volumeHeld = false;
});
$("music-player").addEventListener("change", (e) => {
  musicPlayer = e.target.value;
  renderMusic();
});
$("now-image").addEventListener("load", (e) => (e.target.hidden = false));
$("now-image").addEventListener("error", (e) => (e.target.hidden = true));
setInterval(() => {
  if (!$("page-music").hidden && !document.hidden) refreshMusic();
}, 3000);
// Grafana is optional and only reachable through the LAN proxy, so its links
// stay hidden unless it answers.
fetch("/grafana/api/health")
  .then((r) => {
    if (r.ok)
      document
        .querySelectorAll("[data-history]")
        .forEach((el) => (el.hidden = false));
  })
  .catch(() => {});
refresh();
setInterval(refresh, 5000);
