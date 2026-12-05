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
  toastTimer;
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
  const page = ["overview", "network", "setup"].includes(location.hash.slice(1))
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
  return `<div class="probe">${icon(key === "gateway" ? "network" : key === "internet" ? "globe" : "server")}<div><strong>${names[key]}</strong><small>${escapeHTML(probe.detail)}</small></div><span class="probe-result ${probe.ok ? "" : "failed"}">${probe.ok ? `${probe.latency_ms} ms` : "Check failed"}</span></div>`;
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
        return `<article class="light-card ${on ? "is-on" : ""}" data-entity="${escapeHTML(light.entity_id)}"><div class="light-card-top"><span class="bulb-icon">${icon("bulb")}</span><button class="power-button" data-toggle="${on ? "turn_off" : "turn_on"}" aria-label="Turn ${on ? "off" : "on"} ${escapeHTML(light.name)}" ${available ? "" : "disabled"}>${icon("power")}</button></div><h3>${escapeHTML(light.name)}</h3><p class="light-status">${available ? (on ? "On" : "Off") : "Unavailable"}</p><div class="light-controls">${dim ? `<input type="range" min="1" max="100" value="${Math.max(1, pct)}" data-brightness aria-label="Brightness for ${escapeHTML(light.name)}" ${available ? "" : "disabled"}><span class="brightness-label">${pct}%</span>` : ""}${rgb ? `<label>Color <input type="color" value="${color}" data-color aria-label="Color for ${escapeHTML(light.name)}" ${available ? "" : "disabled"}></label>` : ""}${modes.includes("color_temp") ? `<label>White <input type="range" min="${light.min_color_temp_kelvin}" max="${light.max_color_temp_kelvin}" value="2700" data-temperature aria-label="White temperature for ${escapeHTML(light.name)}" ${available ? "" : "disabled"}></label>` : ""}</div></article>`;
      })
      .join("");
  if (ha.connected)
    return '<div class="empty-card">Home Assistant is connected. Share your bulbs from Apple Home to see them here.</div>';
  const knownLights = data.devices.filter((d) => d.model !== "Unidentified");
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
    count = data.devices.filter((d) => d.discovered).length;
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
  const controllable =
    ha.connected &&
    ha.lights.some((x) => !["unavailable", "unknown"].includes(x.state));
  $("all-off").disabled = !controllable || sending;
  document
    .querySelectorAll("[data-preset]")
    .forEach((b) => (b.disabled = !controllable || sending));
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
    : '<div class="empty-card">No connection changes recorded yet. Monitoring started when the dashboard started.</div>';
  $("device-table").innerHTML =
    data.devices
      .map(
        (d) =>
          `<tr><td>${escapeHTML(d.name)}<small>${escapeHTML(d.model)}</small></td><td>${d.discovered ? "Advertising" : "Not seen"}</td><td>${escapeHTML(d.last_known_ipv4 || "—")}</td><td>${escapeHTML(d.id)}</td></tr>`,
      )
      .join("") ||
    '<tr><td colspan="4">Waiting for Matter discovery.</td></tr>';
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
          "#lights-grid button, #lights-grid input, [data-preset]",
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
$("lights-grid").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-toggle]");
  if (!btn || btn.disabled) return;
  const entity = btn.closest("[data-entity]").dataset.entity;
  sendAll(
    [{ entity_id: entity, action: btn.dataset.toggle }],
    "Light updated.",
  );
});
$("lights-grid").addEventListener("input", (e) => {
  if (e.target.matches("[data-brightness]"))
    e.target.nextElementSibling.textContent = `${e.target.value}%`;
});
$("lights-grid").addEventListener("change", (e) => {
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
$("all-off").addEventListener("click", () =>
  sendAll(
    current.homeassistant.lights
      .filter((l) => !["unavailable", "unknown"].includes(l.state))
      .map((l) => ({ entity_id: l.entity_id, action: "turn_off" })),
    "Lights off.",
  ),
);
document.querySelectorAll("[data-preset]").forEach((button) =>
  button.addEventListener("click", () => {
    const preset = button.dataset.preset;
    const jobs = current.homeassistant.lights
      .filter((l) => !["unavailable", "unknown"].includes(l.state))
      .map((l) => {
        const p = { entity_id: l.entity_id, action: "turn_on" },
          m = l.supported_color_modes || [];
        if (m.some((x) => x !== "onoff"))
          p.brightness_pct =
            preset === "focus" ? 90 : preset === "evening" ? 45 : 25;
        if (
          preset === "relax" &&
          m.some((x) => ["rgb", "rgbw", "rgbww", "hs", "xy"].includes(x))
        )
          p.rgb_color = [151, 108, 223];
        else if (m.includes("color_temp"))
          p.color_temp_kelvin = Math.max(
            l.min_color_temp_kelvin,
            Math.min(l.max_color_temp_kelvin, preset === "focus" ? 4000 : 2700),
          );
        return p;
      });
    sendAll(jobs, `${button.textContent.trim()} set.`);
  }),
);
refresh();
setInterval(refresh, 5000);
