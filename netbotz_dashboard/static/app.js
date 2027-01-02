"use strict";
const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const HOUR = 3600e3, DAY = 24 * HOUR, COLUMNS = 12;
let state = null;       // latest /api/status
let shown = null;       // settings on screen: the saved ones, or the draft while editing
let editing = false, base = "", layout = {};
const widgets = new Map(); // key -> {node, body, update}

// Modules for sensors that are not connected. Names and part numbers are from
// the NetBotz Rack Monitor 450/550/570 manual and compatibility chart.
const SAMPLES = {
  temperature: { label: "Temperature", part: "AP9335T", unit: "DegC", kind: "nbTempSensor", at: 22, swing: 3 },
  humidity: { label: "Humidity", part: "AP9335TH", unit: "PctRH", kind: "nbHumidSensor", at: 42, swing: 8 },
  "spot-fluid": { label: "Spot fluid", part: "NBES0301", states: ["Dry", "Wet"] },
  "rope-leak": { label: "Rope leak", part: "NBES0308", states: ["No Leak", "Leak Detected"] },
  door: { label: "Door", part: "NBES0302, NBES0303", states: ["Open", "Closed"], value: 1 },
  vibration: { label: "Vibration", part: "NBES0306", states: ["None", "Detected"] },
  smoke: { label: "Smoke", part: "NBES0307", states: ["No Smoke", "Smoke Detected"] },
  "dry-contact": { label: "Dry contact", part: "NBES0304 cable", states: ["Open", "Closed"] },
  voltage: { label: "0-5 V input", part: "NBES0305 cable", unit: "volts", kind: "", at: 2.5, swing: 1 },
  current: { label: "4-20 mA input", part: "NBPD0129 pod", unit: "milliamps", kind: "", at: 12, swing: 4 },
  particles: { label: "Particles", part: "NBES0201", unit: "particles", kind: "", at: 300, swing: 150 },
};

function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k in node ? (node[k] = v) : node.setAttribute(k, v);
  node.append(...kids);
  return node;
}
function svg(tag, attrs = {}, text) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}
async function call(path, options = {}) {
  const r = await fetch(path, { signal: AbortSignal.timeout(20000), ...options });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(body.error || `HTTP ${r.status}`), { code: r.status });
  return body;
}

// ---- Regional formatting ----
function parts(ms) {
  const zone = shown.display.time_zone;
  const f = new Intl.DateTimeFormat("en-US", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
    hourCycle: shown.display.time_format === "12h" ? "h12" : "h23", timeZone: zone === "browser" ? undefined : zone });
  return Object.fromEntries(f.formatToParts(ms).map((p) => [p.type, p.value]));
}
function dateOf(p, year = true) {
  const order = { ymd: ["year", "month", "day"], mdy: ["month", "day", "year"], dmy: ["day", "month", "year"] }[shown.display.date_format];
  return order.filter((k) => year || k !== "year").map((k) => p[k]).join(shown.display.date_format === "ymd" ? "-" : "/");
}
function timeOf(p, seconds) {
  const h = p.dayPeriod ? String(+p.hour) : p.hour;
  return `${h}:${p.minute}${seconds ? ":" + p.second : ""}${p.dayPeriod ? " " + p.dayPeriod : ""}`;
}
const when = (ms) => { const p = parts(ms); return `${dateOf(p)} ${timeOf(p, true)}`; };
const clock = (ms) => timeOf(parts(ms), true);
const axisTime = (ms, span) => { const p = parts(ms); return span > 2 * DAY ? dateOf(p, span > 300 * DAY) : timeOf(p, span < 10 * 60e3); };

// ---- Pages ----
// On the overview, ids end in @ and the unit's id. Requests with such an id
// reach the right unit, so most widgets need not know which page they are on.
const onOverview = () => state.page === "overview";
const unitOf = (id) => state.units.find((u) => u.id === id);
const pageOf = (id) => (onOverview() ? `d/${id}/` : id === "overview" ? "../../" : `../${id}/`);
function drawUnits() {
  $("units").hidden = !state.units.length;
  const link = (id, name, n, ok) => el("a", { href: id === state.page ? "" : pageOf(id), ...(id === state.page ? { "aria-current": "page" } : {}) },
    el("span", { className: `level l${ok ? n : 2}`, title: ok ? WORDS[n] : "Not answering" }), ` ${name}`);
  const worst = Math.max(0, ...state.units.map((u) => (u.ok ? u.level : 2)));
  $("units").replaceChildren(link("overview", "Overview", worst, true), ...state.units.map((u) => link(u.id, u.name, u.level, u.ok)));
}

// ---- Sensors ----
const isNumeric = (s) => !s.states.length;
const isTemp = (s) => /degc|celsius/i.test(s.unit);
// Each kind of reading has its own color of the theme.
const hue = (s) => (/DewPoint/.test(s.kind) ? 3 : isTemp(s) ? 1 : /pct|percent/i.test(s.unit) ? 2 : 1);
const isRate = (s) => s.unit === "bit/s";
function rate(v) {
  const [size, name] = v >= 1e9 ? [1e9, "Gb/s"] : v >= 1e6 ? [1e6, "Mb/s"] : v >= 1e3 ? [1e3, "kb/s"] : [1, "b/s"];
  return `${+(v / size).toFixed(v / size < 10 && size > 1 ? 1 : 0)} ${name}`;
}
function bytes(v) {
  const i = Math.min(3, Math.floor(Math.log10(Math.max(1, v)) / 3));
  return `${(v / 1000 ** i).toFixed(i ? 1 : 0)} ${["B", "kB", "MB", "GB"][i]}`;
}
function ago(ms) {
  const m = Math.floor((state.now - ms) / 60e3), h = Math.floor(m / 60), d = Math.floor(h / 24);
  return d ? `${d} d ${h % 24} h` : h ? `${h} h ${m % 60} min` : `${Math.max(0, m)} min`;
}
function unit(s) {
  if (isTemp(s)) return "°" + shown.display.temperature;
  if (/pct|percent/i.test(s.unit)) return "%";
  return s.unit;
}
const convert = (s, v) => (v !== null && isTemp(s) && shown.display.temperature === "F" ? v * 9 / 5 + 32 : v);
function show(s, v) {
  if (v === null || v === undefined) return "No reading";
  if (!isNumeric(s)) return s.states[v] ?? String(v);
  if (isRate(s)) return rate(v);
  const u = unit(s);
  return `${convert(s, v).toFixed(1)}${/^[°%]/.test(u) ? u : " " + u}`;
}
function sensorName(s) {
  const same = state.sensors.filter((o) => o.label === s.label).length > 1;
  return same ? `${s.label} [${s.enclosure}]` : s.label;
}
const sensor = (id) => state.sensors.find((s) => s.id === id);
const hasMotion = () => state.sensors.some((s) => s.kind === "nbCamMotSnr");
function sampleSensor(type) {
  const d = SAMPLES[type];
  return d && { id: type, label: d.label, unit: d.unit || "", kind: d.kind || "", enclosure: "", states: d.states || [], value: d.states ? d.value || 0 : d.at, changed_ms: Date.now() - 2 * HOUR, alerting: 0 };
}
function sampleHistory(type, start, end) {
  const d = SAMPLES[type], points = [];
  for (let i = 0; i < 200; i++) {
    const t = start + (end - start) * i / 200;
    points.push([t, d.at + d.swing * Math.sin(t / (4 * HOUR)) * 0.7 + d.swing * 0.3 * Math.sin(t / HOUR)]);
  }
  return { start, end, points, stats: null };
}

// ---- Warning levels ----
const WORDS = ["OK", "Warning", "Critical"];
const toC = (f) => (f - 32) * 5 / 9;
function parseRule(text) { // the server has already checked it
  if (!text) return null;
  const w = text.split(" ");
  if (w[0] === "warning" || w[0] === "critical") return { level: WORDS.findIndex((x) => x.toLowerCase() === w[0]), state: w.slice(1).join(" ") };
  return { limits: w.map((x) => (x === "-" ? null : x.endsWith("F") ? toC(parseFloat(x)) : parseFloat(x))) };
}
const ruleOf = (s) => parseRule(shown.levels[s.id]);
const limitsOf = (s) => ruleOf(s)?.limits?.map((v) => (v === null ? null : convert(s, v))) ?? null;
// The server decides the level, so the page and Slack always agree.
// Without limits here, an alarm set up in the NetBotz itself is shown instead.
const ownAlarm = (s) => s.alerting && !state.settings.levels[s.id];
const levelOf = (s) => state.alerts.levels[s.id] ?? (ownAlarm(s) ? 2 : state.settings.levels[s.id] && s.value !== null ? 0 : null);
const levelTag = (n) => el("span", { className: `level l${n}` }, WORDS[n]);
function markLevel(w, s) { const n = levelOf(s); w.node.classList.toggle("l1", n === 1); w.node.classList.toggle("l2", n === 2); }
function gaugeRange(s, limits) {
  const given = (limits || []).filter((v) => v !== null), percent = unit(s) === "%";
  let lo, hi;
  if (given.length > 1 && given.at(-1) > given[0]) { const pad = (given.at(-1) - given[0]) / 4; lo = given[0] - pad; hi = given.at(-1) + pad; }
  else if (given.length) { const pad = Math.max(Math.abs(given[0]) / 2, 10); lo = given[0] - pad; hi = given[0] + pad; }
  else if (isTemp(s)) { lo = convert(s, 0); hi = convert(s, 50); }
  else if (percent) { lo = 0; hi = 100; }
  else { const v = Math.abs(s.value ?? 0), top = 10 ** Math.ceil(Math.log10(Math.max(1, v * 1.2))); lo = s.value < 0 ? -top : 0; hi = top; }
  if (percent) { lo = Math.max(0, lo); hi = Math.min(100, hi); }
  if (isRate(s)) lo = Math.max(0, lo);
  return hi > lo ? [lo, hi] : [lo, lo + 1];
}
function gaugeInto(w, s) {
  const limits = limitsOf(s), [lo, hi] = gaugeRange(s, limits), v = convert(s, s.value), n = levelOf(s);
  const at = (x) => Math.PI * (1 - (Math.min(hi, Math.max(lo, x)) - lo) / (hi - lo));
  const point = (a, r) => `${(110 + r * Math.cos(a)).toFixed(2)} ${(104 - r * Math.sin(a)).toFixed(2)}`;
  const arc = (a, b, name) => svg("path", { class: name, d: `M${point(at(a), 84)}A84 84 0 0 1 ${point(at(b), 84)}` });
  const g = svg("svg", { viewBox: "0 0 220 128", role: "img", "aria-label": `${s.label}: ${show(s, s.value)}${n === null ? "" : ", " + WORDS[n]}` });
  const given = (limits || []).some((x) => x !== null);
  if (given) {
    const [lc, lw, hw, hc] = limits, zones = [], gap = (hi - lo) * 0.008;
    let from = lo;
    const upTo = (x, name) => { if (x !== null && x > from) { zones.push([from, Math.min(x, hi), name]); from = x; } };
    upTo(lc, "g2"); upTo(lw, "g1"); upTo(hw ?? hc ?? hi, "g0"); if (hw !== null) upTo(hc ?? hi, "g1"); upTo(hi, hc !== null ? "g2" : "g0");
    zones.forEach(([a, b, name], i) => b > lo && g.append(arc(i ? a + gap : a, i < zones.length - 1 ? b - gap : b, name)));
  } else { g.append(arc(lo, hi, "track")); if (v !== null && v > lo) g.append(arc(lo, v, "fill")); }
  if (v !== null) g.append(svg("line", { class: "needle", x1: 110, y1: 104, x2: point(at(v), 68).split(" ")[0], y2: point(at(v), 68).split(" ")[1] }), svg("circle", { class: "hub", cx: 110, cy: 104, r: 6 }));
  const end = (x) => (isRate(s) ? rate(x) : String(Math.round(x)));
  g.append(svg("text", { x: 26, y: 122, "text-anchor": "middle" }, end(lo)), svg("text", { x: 194, y: 122, "text-anchor": "middle" }, end(hi)));
  w.body.replaceChildren(el("div", { className: "gauge" }, g, el("div", { className: "big" }, show(s, s.value)), ...(n === null ? [] : [levelTag(n)])));
  markLevel(w, s);
}
// Takes entries off the list for everyone. Each belongs to one unit.
async function clearLog(w, rows) {
  const units = new Map();
  for (const r of rows) units.set(r.unit, [...(units.get(r.unit) || []), r.id]);
  try {
    for (const [unit, alerts] of units) await call(`${unit ? `d/${unit}/` : ""}api/alert-clear`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ alerts }) });
    state.alerts.recent = state.alerts.recent.filter((r) => !rows.some((x) => x.id === r.id && x.unit === r.unit)); w.note = "";
  } catch (e) { w.note = `Not cleared: ${e.message}`; setTimeout(() => { w.note = ""; w.update(); }, 8000); }
  w.update();
}
function activeAlert(w, key, level, text) {
  const a = state.alerts.active[key], line = el("span", {}, levelTag(level), ` ${text}`);
  // The NetBotz's own alarms are not kept here, so they cannot be marked.
  if (!a) return el("div", { className: "active-alert" }, line);
  if (a.seen_ms) return el("div", { className: "active-alert seen" }, line, el("span", { className: "sub" }, `Seen ${since(a.seen_ms)}`));
  const b = el("button", {}, "Mark as seen");
  b.onclick = async () => {
    const [sensor, unit] = key.split("@");
    b.disabled = true;
    try {
      const r = await call(`${unit ? `d/${unit}/` : ""}api/alert-seen`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sensor, alert: a.alert }) });
      for (const [k, v] of Object.entries(r.active)) state.alerts.active[unit ? `${k}@${unit}` : k] = v;
      w.note = "";
    } catch (e) { w.note = `Not marked: ${e.message}`; setTimeout(() => { w.note = ""; w.update(); }, 8000); }
    w.update();
  };
  return el("div", { className: "active-alert" }, line, b);
}
function alertsInto(w) {
  // Turns an alert key such as pod.X or appliance@unit into words.
  const say = (key) => {
    const [local, unit] = key.split("@"), prefix = unit ? `${unitOf(unit)?.name ?? unit}: ` : "", s = sensor(key);
    if (local === "appliance") return `${prefix}${unit ? "not answering" : "NetBotz is not answering"}`;
    if (local.startsWith("pod.")) { const p = state.pods[local.slice(4) + (unit ? `@${unit}` : "")]; return `${prefix}${p?.label ?? local.slice(4)} ${p?.state === 1 ? "has an error" : "is disconnected"}`; }
    return s ? `${sensorName(s)}: ${show(s, s.value)}${ownAlarm(s) ? " (the NetBotz’s own alarm, not sent to Slack)" : ""}` : key;
  };
  const a = state.alerts, active = [...Object.entries(a.levels), ...state.sensors.filter(ownAlarm).map((s) => [s.id, 2])];
  const head = active.length ? active.map(([key, n]) => activeAlert(w, key, n, say(key)))
    : [Object.keys(shown.levels).length ? el("p", {}, levelTag(0), " Nothing needs attention")
      : el("p", { className: "sub" }, onOverview() ? "No warning levels are set. Set them on each unit’s own page." : "No warning levels are set. Press Edit, then Warning levels.")];
  const sent = (r) => (r.sent === 1 ? "Sent to Slack" : r.sent === 0 ? "Waiting to send" : r.error === "turned off" ? "Turned off" : r.error ? `Not sent: ${r.error}` : "");
  const test = el("button", {}, "Send test"), note = el("span", { className: "sub" }, w.note || (!a.slack ? "Slack is not set up" : a.error ? `Slack problem: ${a.error}` : !onOverview() && state.settings.messages.all === "off" ? "Slack messages are off" : "Slack is set up"));
  const choose = el("button", { onclick: openMessages }, "Choose alerts"), native = onOverview() ? [] : [el("button", { onclick: () => openRaised(), disabled: editing }, "Alerts of the NetBotz")];
  choose.hidden = test.hidden = !a.slack || onOverview(); choose.disabled = editing; test.disabled = Date.now() < (w.until || 0);
  test.onclick = async () => {
    test.disabled = true; w.until = Date.now() + 10500; w.note = "Sending…"; note.textContent = w.note;
    try { await call("api/alert-test", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); w.note = "Test sent. Check Slack."; } catch (e) { w.note = `Not sent: ${e.message}`; }
    note.textContent = w.note; setTimeout(() => { w.note = ""; w.update(); }, 10500);
  };
  w.body.replaceChildren(...head, el("div", { className: "row" }, note, ...native, choose, test, ...(a.recent.length > 1 ? [el("button", { onclick: () => confirm(`Clear all ${a.recent.length} entries from this list, for everyone?`) && clearLog(w, a.recent) }, "Clear all")] : []), ...(a.recent.length ? helpFor("alerts.clear", "Clear") : [])), el("table", {}, el("tbody", {}, ...a.recent.map((r) => el("tr", {}, el("td", {}, when(r.ms)), el("td", {}, levelTag(r.level)), el("td", {}, `${r.label} ${r.text}`), el("td", { className: "sub" }, sent(r)), el("td", {}, el("button", { onclick: () => clearLog(w, [r]), ariaLabel: `Clear: ${r.label} ${r.text}` }, "Clear")))))));
}

function openMessages() {
  if (editing) return; // saving here would mix with the unsaved layout
  $("messages-note").textContent = "";
  drawMessages(); $("messages").showModal();
}
function drawMessages() {
  const now = state.settings.messages, off = now.all === "off";
  const rows = [["all", "Send alerts to Slack", ""], ["appliance", "The NetBotz stops answering", ""], ["pods", "A camera or sensor pod is disconnected", ""],
    ...state.sensors.filter((s) => state.settings.levels[s.id]).map((s) => [s.id, sensorName(s), show(s, s.value)])];
  $("messages-list").replaceChildren(...rows.map(([key, text, value]) => {
    const box = el("input", { type: "checkbox", checked: now[key] !== "off", disabled: off && key !== "all" });
    box.onchange = () => saveMessage(key, box.checked);
    return el("label", {}, box, text, el("span", { className: "sub" }, value));
  }));
  if (rows.length === 3) $("messages-list").append(el("p", { className: "sub" }, "Sensors appear here once they have warning levels."));
}
async function saveMessage(key, on) {
  const note = $("messages-note"), messages = { ...state.settings.messages, [key]: on ? "on" : "off" };
  if (on && !["all", "appliance", "pods"].includes(key)) delete messages[key];
  note.textContent = "Saving…";
  for (const box of $("messages-list").querySelectorAll("input")) box.disabled = true;
  try {
    state.settings = await call("api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: state.settings.version, settings: { messages } }) });
    applySaved(); render(); note.textContent = "Saved";
  } catch (e) {
    if (e.code === 409) { try { state = await call("api/status"); applySaved(); render(); } catch { /* the next refresh will */ } }
    note.textContent = e.code === 409 ? "Not saved: someone else changed the settings. Now showing theirs; please try again." : `Not saved: ${e.message}`;
  }
  drawMessages();
}

// ---- Camera ----
function orient(img, camera) {
  // The overview shows each camera the way its own page does.
  const { rotate, flip } = camera?.rotate ? camera : shown.camera;
  img.className = rotate === "90" || rotate === "270" ? "side" : "";
  img.style.transform = `${{ none: "", horizontal: "scaleX(-1) ", vertical: "scaleY(-1) " }[flip]}rotate(${rotate}deg)`;
  return img;
}
async function saveCameraSize(unit, size) {
  const base = unit ? `d/${unit}/` : "";
  for (let attempt = 0; ; attempt++) {
    const { settings } = await call(`${base}api/status`);
    try {
      const saved = await call(`${base}api/settings`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: settings.version, settings: { camera: { ...settings.camera, size } } }) });
      if (unit) { for (const c of state.cameras) if (c.id.endsWith(`@${unit}`)) c.size = size; } else if (!editing) { state.settings = saved; applySaved(); }
      return;
    } catch (e) { if (e.code !== 409 || attempt) throw e; }
  }
}
function cameraWidget(w, unit) {
  const mine = () => state.cameras.filter((c) => !unit || c.id.endsWith(`@${unit}`));
  const img = el("img", { alt: "Live camera" }), error = el("p", { hidden: true });
  const pick = el("select", { ariaLabel: "Camera" }), size = el("select", { ariaLabel: "Picture size" });
  w.body.append(el("div", { className: "frame" }, img, error));
  w.title.after(el("div", { className: "row" }, pick, size, ...helpFor("edit.picture", "picture size"), el("button", { onclick: () => camera && openLive(camera), disabled: editing }, "Live view")));
  let camera = null, alive = true;
  const choose = () => {
    camera = mine().find((c) => c.id === pick.value) || mine()[0];
    const sizes = camera?.resolutions || [], saved = camera?.size || shown.camera.size;
    const use = sizes.includes(saved) ? saved : sizes.includes("640x480") ? "640x480" : sizes[0];
    size.replaceChildren(...sizes.map((r) => el("option", { value: r, selected: r === use }, r)));
    w.size = saved;
  };
  pick.addEventListener("change", choose);
  // The size is a setting: it stays until someone chooses another.
  size.addEventListener("change", async () => {
    w.size = size.value;
    if (editing && !unit) { shown.camera.size = size.value; return; }
    try { await saveCameraSize(unit, size.value); } catch (e) { notice(`The camera size was not saved: ${e.message}`); }
  });
  w.update = () => {
    const list = mine();
    if (camera) camera = list.find((c) => c.id === camera.id) || camera;
    orient(img, camera);
    if (pick.options.length !== list.length) {
      pick.replaceChildren(...list.map((c) => el("option", { value: c.id }, c.label)));
      choose();
    } else if (w.size !== (camera?.size || shown.camera.size) && document.activeElement !== size) choose();
    pick.hidden = list.length < 2;
    img.hidden = camera?.connected === false;
    if (!list.length) { error.textContent = "This NetBotz has no camera."; error.hidden = false; }
    else if (img.hidden) { error.textContent = "The camera pod is disconnected. Check its USB cable."; error.hidden = false; w.off = true; }
    else if (w.off) { error.hidden = true; w.off = false; }
  };
  w.close = () => { alive = false; if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src); };
  (async function loop() {
    while (alive) {
      let wait = shown.camera.refresh * 1000;
      if (camera && camera.connected !== false && !document.hidden) {
        try {
          const r = await fetch(`camera/${camera.id}.jpg?res=${size.value}`, { signal: AbortSignal.timeout(20000) });
          if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`);
          const old = img.src;
          img.src = URL.createObjectURL(await r.blob());
          if (old.startsWith("blob:")) URL.revokeObjectURL(old);
          error.hidden = true;
        } catch (e) {
          error.textContent = `No picture: ${e.message}`; error.hidden = false; wait = Math.max(wait, 10000);
        }
      }
      await new Promise((r) => setTimeout(r, wait));
    }
  })();
}

// ---- Charts ----
const L = 58, R = 12, T = 10, B = 24;
function timeAxis(node, start, end, x, y, width) {
  node.append(svg("line", { class: "axis", x1: L, x2: width - R, y1: y, y2: y }));
  const n = width < 420 ? 2 : 4;
  for (let i = 0; i <= n; i++) {
    const t = start + (end - start) * i / n;
    node.append(svg("text", { x: x(t), y: y + 17, "text-anchor": i === 0 ? "start" : i === n ? "end" : "middle" }, axisTime(t, end - start)));
  }
}
function lineChart(s, { start, end, points }, W, H, onZoom) {
  const pts = points.map(([t, v]) => [t, convert(s, v)]);
  const values = pts.map((p) => p[1]).filter((v) => v !== null);
  if (!values.length) return el("p", { className: "sub" }, "No readings in this range.");
  let lo = Math.min(...values), hi = Math.max(...values);
  const raw = Math.max(hi - lo, 2) / Math.max(2, Math.floor(H / 50)), pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * pow).find((m) => m >= raw * 0.999);
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step; if (hi - lo < step / 2) hi += step;
  const x = (t) => L + (t - start) / (end - start) * (W - L - R), y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
  const at = (e) => { const r = g.getBoundingClientRect(); return Math.min(end, Math.max(start, start + ((e.clientX - r.left) / r.width * W - L) / (W - L - R) * (end - start))); };
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${s.label} over time, in ${unit(s)}` });
  const limits = isNumeric(s) && sensor(s.id) ? limitsOf(s) : null;
  for (let v = lo; v <= hi + step / 2; v += step) g.append(svg("line", { class: "grid", x1: L, x2: W - R, y1: y(v), y2: y(v) }), svg("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, isRate(s) ? rate(v) : String(+v.toFixed(2))));
  timeAxis(g, start, end, x, H - B, W);
  // Limits outside the graph are left out rather than squashing the readings.
  limits?.forEach((v, i) => { if (v !== null && v >= lo && v <= hi) g.append(svg("line", { class: `limit l${i % 3 ? 1 : 2}`, x1: L, x2: W - R, y1: y(v), y2: y(v) })); });
  // The appliance records changes only, so a value holds until the next one.
  let d = "", prev = null;
  for (const [t, v] of pts) {
    if (v === null) { if (prev !== null) d += `H${x(t)}`; } else d += prev === null ? `M${x(t)} ${y(v)}` : `H${x(t)}V${y(v)}`;
    prev = v;
  }
  if (prev !== null) d += `H${x(end)}`;
  const brush = svg("rect", { class: "brush", y: T, height: H - T - B, width: 0 });
  const cross = svg("line", { class: "cross", y1: T, y2: H - B, visibility: "hidden" }), dot = svg("circle", { class: "dot", r: 5, visibility: "hidden" });
  g.append(brush, svg("path", { class: "line", d }), cross, dot);
  const tip = el("div", { className: "tip", hidden: true }), box = el("div", { className: "chart" }, g, tip);
  let from = null;
  const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
  g.addEventListener("pointermove", (e) => {
    const t = at(e), p = pts.findLast((q) => q[0] <= t);
    if (from !== null) { brush.setAttribute("x", x(Math.min(from, t))); brush.setAttribute("width", Math.abs(x(t) - x(from))); }
    if (!p) return hide();
    cross.setAttribute("x1", x(t)); cross.setAttribute("x2", x(t)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("visibility", p[1] === null ? "hidden" : "visible");
    if (p[1] !== null) { dot.setAttribute("cx", x(t)); dot.setAttribute("cy", y(p[1])); }
    tip.hidden = false;
    tip.textContent = `${p[1] === null ? "No reading" : isRate(s) ? rate(p[1]) : p[1].toFixed(1) + " " + unit(s)} · ${when(t)}`;
    const r = g.getBoundingClientRect();
    tip.style.left = `${Math.max(0, Math.min(e.clientX - r.left + 10, r.width - tip.offsetWidth))}px`;
  });
  g.addEventListener("pointerleave", hide);
  if (onZoom) {
    g.style.touchAction = "pan-y";
    g.addEventListener("pointerdown", (e) => { from = at(e); g.setPointerCapture(e.pointerId); });
    g.addEventListener("pointercancel", () => { from = null; brush.setAttribute("width", 0); });
    g.addEventListener("pointerup", (e) => {
      if (from === null) return;
      const a = Math.min(from, at(e)), b = Math.max(from, at(e)); from = null; brush.setAttribute("width", 0);
      if (x(b) - x(a) > 8 && b - a > 60e3) onZoom(Math.round(a), Math.round(b));
    });
  }
  return box;
}
const duration = (e) => {
  if (!e.end_ms) return "still going";
  const s = Math.max(1, Math.round((e.end_ms - e.start_ms) / 1000));
  return s < 90 ? `${s} s` : `${Math.round(s / 60)} min`;
};
function motionStrip({ start, end, events }, W) {
  const x = (t) => L + (t - start) / (end - start) * (W - L - R);
  const g = svg("svg", { viewBox: `0 0 ${W} 54`, role: "img", "aria-label": "Motion timeline" });
  timeAxis(g, start, end, x, 30, W);
  for (const e of events) {
    const m = svg("rect", { class: "mark", x: x(e.start_ms), y: 8, height: 22, width: Math.max(2, x(Math.min(e.end_ms || end, end)) - x(e.start_ms)), rx: 1 });
    m.append(svg("title", {}, `${when(e.start_ms)}, ${duration(e)}`));
    g.append(m);
  }
  return el("div", { className: "strip" }, g);
}
const shortDate = (ms) => { const p = parts(ms); return dateOf(p) === dateOf(parts(state.now)) ? "Today" : dateOf(p); };
function motionPictures(events, limit) {
  return el("div", { className: "events" }, ...events.filter((e) => e.file).slice(0, limit).map((e) => {
    const b = el("button", { className: "event" }, el("div", { className: "frame" }, orient(el("img", { src: `snapshots/${e.file}`, loading: "lazy", alt: "" }))),
      el("strong", {}, clock(e.start_ms)), el("small", {}, `${shortDate(e.start_ms)}, ${duration(e)}`));
    b.addEventListener("click", () => {
      $("viewer-text").textContent = `Motion ${when(e.start_ms)}, ${duration(e)}. Picture taken ${when(e.taken_ms)}.`;
      orient($("viewer-image")).src = `snapshots/${e.file}`;
      $("viewer").showModal();
    });
    return b;
  }));
}
function motionTable(events) {
  const rows = events.slice(0, 500).map((e) => el("tr", {}, el("td", {}, when(e.start_ms)), el("td", {}, duration(e)), el("td", {}, e.file ? "Picture" : e.error ? "Picture failed" : "No picture")));
  return el("details", {}, el("summary", {}, "List every event"), el("div", { className: "scroll" }, el("table", {}, el("tbody", {}, ...rows))));
}
const motionSummary = ({ events }) => (events.length ? `Last motion ${when(events[0].start_ms)} (${duration(events[0])}). ${events.length} in this range.` : "No motion recorded in this range.");

// ---- Widgets ----
// "camera@unit" is a camera widget, "gauge:SENSOR@unit" a gauge of a sensor.
function typeOf(key) { const [type, id] = key.split(":"); return id === undefined ? [type.split("@")[0], undefined] : [type, id]; }
function titleOf(key) {
  const [type, id] = typeOf(key), unit = key.split("@")[1];
  if (type === "unit") return unitOf(unit)?.name ?? unit;
  if (type === "camera") return unit ? `${unitOf(unit)?.name ?? unit}: Camera` : "Camera";
  if (type === "status") return "All sensors";
  if (type === "device") return "Device";
  if (type === "alerts") return "Alerts";
  if (type === "motion") return "Motion";
  if (type === "sample") return SAMPLES[id]?.label || id;
  const s = sensor(id);
  return s ? sensorName(s) : id;
}
const range = () => { const end = state.now; return [end - $("hours").value * HOUR, end]; };
const since = (ms) => { const p = parts(ms); return dateOf(p) === dateOf(parts(state.now)) ? timeOf(p) : dateOf(p); };
function valueInto(w, s) {
  markLevel(w, s);
  const n = levelOf(s), top = el("div", { className: "top" }, el("div", { className: "big" }, show(s, s.value)),
    el("div", { className: "sub" }, n ? levelTag(n) : s.changed_ms ? `since ${since(s.changed_ms)}` : ""));
  if (!w.spark) { w.spark = el("div", { className: "spark" }); w.body.replaceChildren(el("div", { className: "reading" }, top, w.spark)); }
  else w.body.firstChild.firstChild.replaceWith(top);
}
function plainInto(w, s) {
  markLevel(w, s);
  const n = levelOf(s);
  w.spark = null; w.mark = "";
  w.body.replaceChildren(el("div", { className: "reading plain" }, el("div", { className: "big" }, show(s, s.value)), ...(n ? [levelTag(n)] : [])));
}
function trendPick(key) {
  const [type, id] = typeOf(key), s = type === "value" && sensor(id);
  if (!s || !isNumeric(s)) return [];
  const box = el("input", { type: "checkbox", checked: shown.trend[id] !== "off" });
  box.onchange = () => { shown.trend = { ...shown.trend }; if (box.checked) delete shown.trend[id]; else shown.trend[id] = "off"; widgets.get(key).update(); };
  return [el("span", { className: "trend-pick" }, el("label", {}, box, " Trend line"), ...helpFor("edit.trend", "Trend line"))];
}
function sparkline({ start, end, points }) {
  const values = points.map((p) => p[1]).filter((v) => v !== null);
  if (!values.length) return "";
  start = Math.min(Math.max(start, points[0][0]), end - 60e3); // fill the tile even with little history
  // A nearly steady reading should look steady, so never zoom in past 2 units.
  const mid = (Math.min(...values) + Math.max(...values)) / 2, half = Math.max(1, (Math.max(...values) - Math.min(...values)) / 2);
  const x = (t) => (Math.max(start, t) - start) / (end - start) * 300, y = (v) => 37 - (v - mid + half) / (2 * half) * 34;
  let line = "", area = "", prev = null, from = 0;
  const stop = (t) => { line += `H${x(t)}`; area += `H${x(t)}V40H${from}Z`; };
  for (const [t, v] of points) {
    if (v === null) { if (prev !== null) stop(t); }
    else if (prev === null) { from = x(t); line += `M${from} ${y(v)}`; area += `M${from} ${y(v)}`; }
    else { line += `H${x(t)}V${y(v)}`; area += `H${x(t)}V${y(v)}`; }
    prev = v;
  }
  if (prev !== null) stop(end);
  const g = svg("svg", { viewBox: "0 0 300 40", preserveAspectRatio: "none", "aria-hidden": "true" });
  g.append(svg("path", { class: "area", d: area }), svg("path", { class: "line", d: line }));
  return g;
}
async function trendInto(w, load) {
  const mark = $("hours").value;
  if (w.busy || (w.mark === mark && Date.now() - w.drawn < 60000)) return;
  w.busy = true;
  try { w.spark.replaceChildren(await load(...range())); w.mark = mark; w.drawn = Date.now(); }
  catch (e) { console.warn("trend line", e.message); }
  finally { w.busy = false; }
}
async function chartInto(w, s, load) {
  const mark = `${$("hours").value}|${w.body.clientWidth}|${w.body.clientHeight}|${JSON.stringify([shown.display, shown.levels])}`;
  if (w.busy || (w.mark === mark && (Date.now() - w.drawn < 30000 || w.body.matches(":hover")))) return;
  w.busy = true;
  try {
    const data = await load(...range());
    const box = w.body;
    box.replaceChildren(lineChart(s, data, Math.max(260, box.clientWidth), matchMedia("(max-width:699px)").matches ? 200 : Math.max(110, box.clientHeight - 2)));
    w.mark = mark; w.drawn = Date.now();
  } catch (e) { if (!w.drawn) w.body.replaceChildren(el("p", { className: "sub" }, `Could not load: ${e.message}`)); }
  finally { w.busy = false; }
}
const history = (id) => (a, b) => call(`api/history?sensor=${encodeURIComponent(id)}&start=${a}&end=${b}`);
const SPEAKER = [["path", { class: "cone", d: "M4 18h8l12-9v30l-12-9H4z" }], ["path", { class: "wave", d: "M30 18q5 6 0 12" }], ["path", { class: "wave", d: "M36 12q10 12 0 24" }]];
function speakerInto(w, s) {
  if (!w.speaker) {
    const icon = svg("svg", { viewBox: "0 0 48 48", "aria-hidden": "true" });
    icon.append(...SPEAKER.map(([tag, a]) => svg(tag, a)));
    const pick = el("select", { ariaLabel: "Test sound" }), play = el("button", {}, "Play test");
    const big = el("div", { className: "big" }), sub = el("div", { className: "sub" });
    const box = el("div", { className: "speaker" }, icon, el("div", { className: "words" }, big, sub), el("div", { className: "controls" }, pick, play));
    w.speaker = { box, pick, play, big, sub, message: "", until: 0 };
    w.body.replaceChildren(box);
    play.onclick = async () => {
      const o = w.speaker;
      play.disabled = true; o.until = Date.now() + 10500; o.message = "Starting…"; sub.textContent = o.message;
      try {
        const r = await call("api/speaker-test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sound: pick.value }) });
        state.speaker.tests = r.tests; o.message = "Sent to the speaker"; box.classList.add("playing");
        setTimeout(() => box.classList.remove("playing"), 6000);
      } catch (e) { o.message = `Not played: ${e.message}`; }
      sub.textContent = o.message;
      setTimeout(() => { o.message = ""; w.update(); }, Math.max(0, o.until - Date.now()));
    };
  }
  const o = w.speaker, { sounds, tests } = state.speaker;
  o.box.classList.toggle("on", s.value === 1);
  o.big.textContent = show(s, s.value);
  if (!o.message) o.sub.textContent = tests.length ? `Last test ${when(tests[0].ms)}` : sounds.length ? "Not tested yet" : "No audio alert to test with";
  if (o.pick.options.length !== sounds.length) o.pick.replaceChildren(...sounds.map((x) => el("option", { value: x.id }, x.label)));
  o.pick.hidden = sounds.length < 2; o.play.hidden = !sounds.length;
  o.play.disabled = s.value !== 1 || Date.now() < o.until;
}
function trafficMirror({ start, end }, received, sent) {
  // Received rises above the middle line, sent falls below it, on one scale.
  const all = [...received, ...sent].map((p) => p[1]).filter((v) => v !== null);
  if (!all.length) return el("div", { className: "sub" }, "Measuring traffic…");
  const first = Math.min(...[received, sent].filter((p) => p.length).map((p) => p[0][0]));
  start = Math.min(Math.max(start, first), end - 60e3);
  const top = Math.max(...all, 1), x = (t) => (Math.max(start, t) - start) / (end - start) * 300;
  const g = svg("svg", { viewBox: "0 0 300 40", preserveAspectRatio: "none", "aria-hidden": "true" });
  for (const [points, name, way] of [[received, "rx", -1], [sent, "tx", 1]]) {
    let d = "";
    points.forEach(([t, v], i) => { if (v !== null) d += `M${x(t)} 20V${20 + way * 19 * v / top}H${x(points[i + 1]?.[0] ?? end)}V20Z`; });
    g.append(svg("path", { class: name, d }));
  }
  g.append(svg("line", { class: "mid", x1: 0, x2: 300, y1: 20, y2: 20 }));
  return g;
}
const rates = () => ["received", "sent"].map((k) => sensor(`snmp.${k}`)?.value ?? null);
function networkInto(w, s) {
  const n = state.network, [rx, tx] = rates(), text = (v) => (v === null ? "–" : rate(v));
  markLevel(w, s);
  const top = el("div", { className: "top" }, el("div", { className: "big" }, show(s, s.value)),
    el("div", { className: "sub" }, n.ok ? `${rate(n.speed)}${n.errors ? `, ${n.errors} errors` : ", no errors"}` : "No SNMP answer"),
    el("div", { className: "rates" }, el("span", { className: "rx", title: "Received by the NetBotz" }, el("i", {}, "↓ "), text(rx)), el("span", { className: "tx", title: "Sent by the NetBotz" }, el("i", {}, "↑ "), text(tx))));
  if (!w.spark) { w.spark = el("div", { className: "spark" }); w.body.replaceChildren(el("div", { className: "reading" }, top, w.spark)); }
  else w.body.firstChild.firstChild.replaceWith(top);
  trendInto(w, async (a, b) => { const [p, q] = await Promise.all([history("snmp.received")(a, b), history("snmp.sent")(a, b)]); return trafficMirror(p, p.points, q.points); });
}
const fact = (name, value, help) => el("div", {}, el("span", { className: "sub" }, name, ...(help ? helpFor(help, name) : [])), el("strong", {}, value));
function networkFacts() {
  const n = state.network;
  if (!n?.ok) return [fact("Network", n ? "No SNMP answer" : "SNMP is off")];
  return [fact("Link", `${n.name}, ${rate(n.speed)}`), fact("Received since restart", bytes(n.received)), fact("Sent since restart", bytes(n.sent)), fact("Errors", String(n.errors))];
}
function deviceFacts() {
  const p = state.product, n = state.network, off = state.appliance.clock_offset_ms;
  return [fact("Model", p.model || "Unknown"), fact("Firmware", p.firmware || "Unknown"), ...(n?.ok ? [fact("Running for", ago(n.started_ms))] : []),
    fact("Clock", off === null ? "Unknown" : Math.abs(off) < 2000 ? "Correct" : `${Math.round(Math.abs(off) / 1000)} s ${off < 0 ? "behind" : "ahead"}`, "device.clock"), ...networkFacts()];
}
function unitInto(w, id) {
  const u = unitOf(id);
  if (!u) return w.body.replaceChildren(el("p", { className: "sub" }, "This NetBotz was removed."));
  const n = u.ok ? u.level : 2;
  w.node.classList.toggle("l1", n === 1); w.node.classList.toggle("l2", n === 2);
  const here = state.sensors.filter((s) => s.id.endsWith(`@${id}`) && s.value !== null && isNumeric(s) && (isTemp(s) || unit(s) === "%") && !/DewPoint/.test(s.kind)).slice(0, 4);
  w.body.replaceChildren(el("div", { className: "row" }, levelTag(n), el("span", { className: "sub" }, u.ok ? u.model : "Not answering"), el("a", { className: "unit-link", href: pageOf(id) }, "Open page")),
    el("div", { className: "facts" }, ...here.map((s) => fact(s.label.slice(u.name.length + 2), u.ok ? show(s, s.value) : "–"))));
}
function build(key) {
  const [type, id] = typeOf(key), unit = key.split("@")[1];
  const body = el("div", { className: "body" }), title = el("h2"), node = el("section", { className: "widget" }, title, body);
  const w = { node, body, title, update() {} };
  const clickable = type === "motion" || type === "value" || type === "chart" || type === "gauge";
  title.append(clickable ? el("button", { title: "Open a closer look", onclick: () => !editing && openDetail(type === "motion" ? "motion" : id) }, titleOf(key)) : titleOf(key));
  node.classList.toggle("graph", type === "chart");
  if (type === "camera") cameraWidget(w, unit);
  else if (type === "unit") w.update = () => unitInto(w, unit);
  else if (type === "alerts") w.update = () => alertsInto(w);
  else if (type === "device") w.update = () => body.replaceChildren(el("div", { className: "facts" }, ...deviceFacts()));
  else if (type === "status") w.update = () => {
    const list = [...state.sensors].sort((a, b) => (levelOf(b) || 0) - (levelOf(a) || 0) || (a.value === null) - (b.value === null) || a.label.localeCompare(b.label));
    body.replaceChildren(el("table", {}, el("tbody", {}, ...list.map((s) => el("tr", { className: s.value === null ? "off" : "" }, el("td", {}, sensorName(s)), el("td", {}, show(s, s.value), ...(levelOf(s) ? [" ", levelTag(levelOf(s))] : [])))))));
  };
  else if (type === "motion") w.update = async () => {
    const mark = `${$("hours").value}|${body.clientWidth}|${JSON.stringify(shown)}`;
    if (w.busy || (w.mark === mark && Date.now() - w.drawn < 15000)) return;
    w.busy = true;
    try {
      const [a, b] = range(), data = await call(`api/motion?start=${a}&end=${b}`);
      body.replaceChildren(el("p", {}, motionSummary(data)), motionStrip(data, Math.max(260, body.clientWidth)), el("div", { className: "scrolls" }, motionPictures(data.events, 24)));
      w.mark = mark; w.drawn = Date.now();
    } catch (e) { if (!w.drawn) body.replaceChildren(el("p", { className: "sub" }, `Could not load: ${e.message}`)); }
    finally { w.busy = false; }
  };
  else if (type === "sample") {
    title.append(el("span", { className: "sample" }, "sample"));
    w.update = () => {
      const s = sampleSensor(id);
      if (!s) return body.replaceChildren(el("p", { className: "sub" }, "Unknown sample type."));
      if (isNumeric(s)) return chartInto(w, s, async (a, b) => sampleHistory(id, a, b));
      valueInto(w, s);
      w.spark.replaceChildren(el("div", { className: "sub" }, `Made-up data. Sensor: ${SAMPLES[id].part}`));
    };
  } else w.update = () => {
    const s = sensor(id);
    if (!s) return (w.spark = w.speaker = null), body.replaceChildren(el("p", { className: "sub" }, "This sensor has not been seen. It appears here once it is connected."));
    for (const n of [2, 3]) w.node.classList.toggle(`hue${n}`, hue(s) === n);
    if (type === "chart") return chartInto(w, s, history(id));
    if (type === "gauge") return gaugeInto(w, s);
    if (s.kind === "nbSpeakerPlugSnr" && !onOverview()) return speakerInto(w, s);
    if (s.kind === "nbLinkStatusSnr" && state.network) return networkInto(w, s);
    if (!w.spark) body.replaceChildren();
    if (isNumeric(s) && shown.trend[s.id] === "off") return plainInto(w, s);
    valueInto(w, s);
    if (isNumeric(s)) trendInto(w, async (a, b) => sparkline(await history(id)(a, b)));
  };
  return w;
}

// ---- Layout ----
function automatic() {
  const live = state.sensors.filter((s) => isNumeric(s) && s.value !== null), out = {};
  if (onOverview()) {
    state.units.forEach((u, i) => { out[`unit@${u.id}`] = [1 + (i % 3) * 4, 1 + Math.floor(i / 3) * 3, 4, 3]; });
    let row = 1 + Math.ceil(state.units.length / 3) * 3;
    const seen = state.units.filter((u) => state.cameras.some((c) => c.id.endsWith(`@${u.id}`)));
    seen.forEach((u, i) => { out[`camera@${u.id}`] = [1 + (i % 2) * 6, row + Math.floor(i / 2) * 7, 6, 7]; });
    row += Math.ceil(seen.length / 2) * 7;
    out.alerts = [1, row, 12, 4];
    return out;
  }
  const camera = state.cameras.length > 0;
  if (camera) out.camera = [1, 1, 7, 8];
  out.status = camera ? [8, 1, 5, 8] : [1, 1, 12, 6];
  let row = camera ? 9 : 7;
  live.slice(0, 24).forEach((s, i) => { out[`value:${s.id}`] = [1 + (i % 4) * 3, row + Math.floor(i / 4) * 2, 3, 2]; });
  row += Math.ceil(Math.min(live.length, 24) / 4) * 2;
  if (hasMotion()) { out.motion = [1, row, 12, 6]; row += 6; }
  live.slice(0, 24).forEach((s, i) => { out[`chart:${s.id}`] = [1 + (i % 2) * 6, row + Math.floor(i / 2) * 4, 6, 4]; });
  return out;
}
const overlaps = (a, b) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
function settle(items, fixed) {
  const placed = fixed ? { [fixed]: items[fixed] } : {};
  const rest = Object.keys(items).filter((k) => k !== fixed).sort((a, b) => items[a][1] - items[b][1] || items[a][0] - items[b][0]);
  for (const k of rest) {
    const [c, , w, h] = items[k];
    let row = 1;
    while (Object.values(placed).some((p) => overlaps([c, row, w, h], p))) row++;
    placed[k] = [c, row, w, h];
  }
  return placed;
}
const narrow = () => matchMedia("(max-width:699px)").matches;
// On a phone there is one column, with an order of its own.
function phoneKeys() {
  const placed = Object.keys(layout).sort((a, b) => layout[a][1] - layout[b][1] || layout[a][0] - layout[b][0]);
  const first = shown.phone.order.filter((k) => k in layout);
  return [...first, ...placed.filter((k) => !first.includes(k))].filter((k) => !shown.phone.hidden.includes(k));
}
function position() {
  const keys = Object.keys(layout), column = phoneKeys();
  for (const k of keys) {
    const [c, r, w, h] = layout[k], node = widgets.get(k).node;
    node.style.gridColumn = narrow() ? "1" : `${c} / span ${w}`;
    node.style.gridRow = narrow() ? "auto" : `${r} / span ${h}`;
    node.style.order = narrow() ? column.indexOf(k) : 0;
    node.hidden = narrow() && !column.includes(k);
  }
}
function render() {
  const auto = shown.display.title === "auto", p = state.product, plain = auto && !state.name;
  document.title = $("title").textContent = plain ? p.model || "NetBotz" : auto ? state.name : shown.display.title;
  $("levels-open").hidden = $("config-open").hidden = onOverview();
  if (!state.config) $("config-open").hidden = true; $("shared-note").hidden = !state.units.length;
  $("model").textContent = plain ? p.name || "" : [p.model, p.name].filter(Boolean).join(", ");
  if (shown.display.theme === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = shown.display.theme;
  const keys = Object.keys(layout);
  for (const [k, w] of widgets) if (!(k in layout)) { w.close?.(); w.node.remove(); widgets.delete(k); }
  for (const k of keys) if (!widgets.has(k)) { const w = build(k); widgets.set(k, w); $("grid").append(w.node); if (editing) decorate(k); }
  position();
  for (const w of widgets.values()) w.update();
}
function applySaved() {
  shown = structuredClone({ display: state.settings.display, camera: state.settings.camera, levels: state.settings.levels, messages: state.settings.messages, phone: state.settings.phone, sound: state.settings.sound, trend: state.settings.trend });
  base = state.settings.version;
  const saved = state.settings.layout;
  layout = Object.keys(saved).length ? structuredClone(saved) : automatic();
}

// ---- Editing ----
const SIZES = { Small: [3, 2], Medium: [4, 3], Wide: [6, 4], Large: [6, 6], "Full width": [12, 6] };
function sizePicker(key) {
  const pick = el("select", { className: "sizes", ariaLabel: `Size of ${titleOf(key)}`, title: HELP["edit.size"] });
  const fill = () => {
    const now = layout[key], text = ([, , w, h]) => `${w} × ${h}`;
    const others = Object.keys(layout).filter((k) => k !== key);
    pick.replaceChildren(el("option", { value: "" }, text(now)),
      el("optgroup", { label: "Standard sizes" }, ...Object.entries(SIZES).map(([n, z]) => el("option", { value: z.join() }, `${n} (${z.join(" × ")})`))),
      el("optgroup", { label: "Same size as" }, ...others.map((k) => el("option", { value: layout[k].slice(2).join() }, `${titleOf(k)}${k.startsWith("chart:") ? " graph" : k.startsWith("gauge:") ? " gauge" : ""} (${text(layout[k])})`))));
  };
  pick.addEventListener("pointerdown", fill); pick.addEventListener("focus", fill);
  pick.addEventListener("change", () => {
    if (!pick.value) return;
    const [w, h] = pick.value.split(",").map(Number), [c, r] = layout[key];
    change(key, [c, r, w, h], true); layout = settle(layout); render(); fill();
  });
  widgets.get(key).fill = fill; fill();
  return pick;
}
function phoneBar(key) {
  const move = (by) => { const all = phoneKeys(), i = all.indexOf(key), j = i + by; if (j < 0 || j >= all.length) return; [all[i], all[j]] = [all[j], all[i]]; shown.phone = { ...shown.phone, order: all }; position(); widgets.get(key).node.scrollIntoView({ block: "nearest" }); };
  const hide = () => { shown.phone = { ...shown.phone, hidden: [...shown.phone.hidden, key] }; position(); };
  return el("div", { className: "phone-bar" }, el("button", { onclick: () => move(-1) }, "▲ Up"), el("button", { onclick: () => move(1) }, "▼ Down"), el("button", { onclick: hide }, "Hide"), ...helpFor("edit.phone", "phone layout"));
}
function showSize(key, on) {
  const node = widgets.get(key).node;
  node.querySelector(".badge")?.remove();
  const [, , w, h] = layout[key];
  if (on) node.append(el("div", { className: "badge" }, `${w} × ${h}`));
  for (const [k, o] of widgets) o.node.classList.toggle("same", on && k !== key && layout[k]?.[2] === w && layout[k]?.[3] === h);
}
function decorate(key) {
  const w = widgets.get(key), node = w.node;
  node.tabIndex = 0;
  node.setAttribute("aria-label", `${titleOf(key)}. Arrow keys move, Shift and arrows resize, Delete removes.`);
  w.extra = [el("button", { className: "remove", ariaLabel: `Remove ${titleOf(key)}`, onclick: () => removeWidget(key) }, "✕"), el("div", { className: "sizer" }), sizePicker(key), phoneBar(key), ...trendPick(key), el("span", { className: "size-help" }, ...helpFor("edit.size", "size"))];
  node.append(...w.extra.slice(0, 3), ...w.extra.slice(4)); w.title.after(w.extra[3]);
  w.down = (e) => {
    if (narrow() || e.button || e.target.closest("button, select, label")) return;
    // With a finger, only the title and the corner drag, so the page can scroll.
    if (e.pointerType === "touch" && !e.target.closest("h2, .sizer")) return;
    e.preventDefault(); node.focus({ preventScroll: true });
    const size = e.target === w.extra[1], origin = layout, first = [...layout[key]], grid = $("grid").getBoundingClientRect();
    const cw = (grid.width - 32 + 12) / COLUMNS, x0 = e.pageX, y0 = e.pageY;
    node.setPointerCapture(e.pointerId); node.classList.add("moving");
    const move = (m) => {
      const dx = Math.round((m.pageX - x0) / cw), dy = Math.round((m.pageY - y0) / 72);
      change(key, size ? [first[0], first[1], first[2] + dx, first[3] + dy] : [first[0] + dx, first[1] + dy, first[2], first[3]], true, origin);
      if (size) showSize(key, true);
    };
    if (size) showSize(key, true);
    const up = () => {
      node.removeEventListener("pointermove", move); node.classList.remove("moving"); showSize(key, false);
      layout = settle(layout); render();
    };
    node.addEventListener("pointermove", move);
    node.addEventListener("lostpointercapture", up, { once: true });
  };
  w.key = (e) => {
    if (e.target !== node) return;
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key], p = layout[key];
    if (e.key === "Delete") return removeWidget(key);
    if (!d || narrow()) return;
    e.preventDefault();
    change(key, e.shiftKey ? [p[0], p[1], p[2] + d[0], p[3] + d[1]] : [p[0] + d[0], p[1] + d[1], p[2], p[3]], true);
  };
  node.addEventListener("pointerdown", w.down);
  node.addEventListener("keydown", w.key);
}
// `from` is the layout when a drag began, so widgets passed over on the way
// return to their places instead of being pushed further with every step.
function change(key, [c, r, w, h], keep, from = layout) {
  w = Math.max(2, Math.min(COLUMNS, w)); h = Math.max(2, Math.min(40, h));
  c = Math.max(1, Math.min(COLUMNS - w + 1, c)); r = Math.max(1, Math.min(400, r));
  if (String(layout[key]) === String([c, r, w, h])) return;
  layout = settle({ ...from, [key]: [c, r, w, h] }, keep ? key : undefined);
  position();
  for (const w of widgets.values()) w.fill?.();
}
function removeWidget(key) { const next = { ...layout }; delete next[key]; layout = settle(next); render(); }
function setEditing(on) {
  editing = on;
  document.body.classList.toggle("editing", on);
  $("edit").hidden = on; $("edit-bar").hidden = !on; $("edit-help").hidden = !on;
  $("edit-help").textContent = narrow() ? "Put widgets in the order you want on phones, or hide them there. This does not change the layout on larger screens. Save when you are done."
    : "Drag a widget to move it, or drag its corner to resize it. Everything snaps to the grid. To match sizes exactly, pick “Same size as” from the size menu on a widget; while you resize, widgets of the same size are outlined. Nothing changes for others until you save.";
  for (const [k, w] of widgets) {
    if (on) decorate(k);
    else if (w.extra) {
      w.extra.forEach((n) => n.remove()); w.extra = w.fill = null; w.node.removeAttribute("tabindex"); w.node.removeAttribute("aria-label");
      w.node.removeEventListener("pointerdown", w.down); w.node.removeEventListener("keydown", w.key);
    }
  }
}
function notice(text) { $("notice").textContent = text || ""; $("notice").hidden = !text; }
$("edit").onclick = () => { if (!state) return; applySaved(); render(); setEditing(true); };
$("cancel").onclick = () => { setEditing(false); notice(); applySaved(); render(); };
$("reset").onclick = () => { layout = automatic(); render(); };
$("save").onclick = async () => {
  $("save").disabled = true;
  try {
    layout = settle(layout);
    state.settings = await call("api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: base, settings: onOverview() ? { display: shown.display, phone: shown.phone, trend: shown.trend, layout } : { ...shown, layout } }) });
    setEditing(false); notice(); applySaved(); render();
  } catch (e) {
    notice(e.code === 409 ? "Not saved: the settings changed while you were editing. Press Cancel to load them, then make your changes again." : `Not saved: ${e.message}`);
  } finally { $("save").disabled = false; }
};
$("add").onclick = () => {
  const real = onOverview() ? ["alerts", ...state.units.flatMap((u) => [`unit@${u.id}`, ...(state.cameras.some((c) => c.id.endsWith(`@${u.id}`)) ? [`camera@${u.id}`] : [])]),
    ...state.sensors.flatMap((s) => [`value:${s.id}`, ...(isNumeric(s) ? [`gauge:${s.id}`, `chart:${s.id}`] : [])])] : ["camera", "status", "device", "alerts", ...(hasMotion() ? ["motion"] : []), ...state.sensors.flatMap((s) => [`value:${s.id}`, ...(isNumeric(s) ? [`gauge:${s.id}`, `chart:${s.id}`] : [])])];
  const button = (key, text) => el("button", { onclick: () => {
    const [type, id] = typeOf(key), bottom = Math.max(0, ...Object.values(layout).map((p) => p[1] + p[3] - 1));
    const size = { camera: [7, 8], status: [5, 8], device: [6, 3], alerts: [6, 4], gauge: [3, 4], unit: [4, 3], motion: [12, 6], chart: [6, 4], value: [3, 2] }[type] || (SAMPLES[id].states ? [3, 3] : [6, 4]);
    layout = settle({ ...layout, [key]: [1, bottom + 1, ...size] });
    render(); $("picker").close(); widgets.get(key).node.scrollIntoView({ block: "center" });
  } }, text);
  const again = () => narrow() ? shown.phone.hidden.filter((k) => k in layout).map((k) => el("button", { onclick: () => { shown.phone = { ...shown.phone, hidden: shown.phone.hidden.filter((x) => x !== k) }; position(); $("picker").close(); } }, `Show on phones again: ${label(k)}`)) : [];
  const label = (k) => titleOf(k) + (k.startsWith("chart:") ? ": graph" : k.startsWith("gauge:") ? ": gauge" : k.startsWith("unit@") ? ": summary" : k.startsWith("value:") ? ": current reading" : "");
  $("picker-list").replaceChildren(...again(), ...real.filter((k) => !(k in layout)).map((k) => button(k, label(k))),
    ...Object.entries(onOverview() ? {} : SAMPLES).filter(([t]) => !(`sample:${t}` in layout)).map(([t, d]) => button(`sample:${t}`, `${d.label} (sample; ${d.part})`)));
  $("picker").showModal();
};
$("options").onclick = () => {
  // Each camera is set up on its own unit's page.
  for (const n of ["rotate", "flip", "refresh"]) $("settings-form").elements[n].closest("label").hidden = onOverview();
  for (const f of $("settings-form").elements) if (f.name) f.value = (f.name in shown.display ? shown.display : shown.camera)[f.name];
  markTheme(); $("settings").showModal();
};
const THEMES = [["auto", "Same as device"], ["light", "Light"], ["dark", "Dark"], ["grafana", "Grafana style"], ["ubuntu", "Ubuntu style"], ["ubuntu-light", "Ubuntu style, light"], ["nord", "Nord style"], ["dracula", "Dracula style"], ["solarized", "Solarized style, dark"], ["solarized-light", "Solarized style, light"], ["gruvbox", "Gruvbox style"], ["synthwave", "Synthwave"], ["ocean", "Ocean: teal, coral, gold"], ["midnight", "Midnight blue"], ["slate", "Slate"], ["panels", "Control room"], ["terminal", "Green terminal"], ["amber", "Amber terminal"], ["paper", "Paper"], ["contrast", "High contrast"]];
$("themes").replaceChildren(...THEMES.map(([id, name]) => {
  const b = el("button", { type: "button", className: "swatch", onclick: () => { const f = $("settings-form").elements.theme; f.value = id; f.dispatchEvent(new Event("change", { bubbles: true })); } },
    name, el("i", {}, el("b"), el("b"), el("b")));
  b.dataset.pick = id;
  if (id !== "auto") b.dataset.theme = id;
  return b;
}));
const markTheme = () => { for (const b of $("themes").children) b.setAttribute("aria-pressed", String(b.dataset.pick === shown.display.theme)); };
$("zones").replaceChildren(...["browser", ...(Intl.supportedValuesOf?.("timeZone") || [])].map((z) => el("option", { value: z })));
$("settings-form").addEventListener("change", (e) => {
  const { name, value } = e.target;
  if (!e.target.checkValidity()) return;
  if (name === "time_zone" && value !== "browser") {
    try { new Intl.DateTimeFormat("en", { timeZone: value }); } catch { e.target.value = shown.display.time_zone; return; }
  }
  if (name in shown.display) shown.display[name] = value; else shown.camera[name] = name === "refresh" ? +value : value;
  render(); markTheme();
});

// Rough comfort and equipment limits, in Celsius and percent.
const SUGGESTED = { DegC: [10, 15.5, 26.5, 32], PctRH: [10, 20, 60, 70] };
$("levels-open").onclick = () => {
  $("levels-error").textContent = "";
  const number = (s, v) => (v === null || v === undefined ? "" : String(+v.toFixed(isRate(s) ? 0 : 1)));
  $("levels-numbers").replaceChildren(...state.sensors.filter((s) => isNumeric(s) && (s.value !== null || shown.levels[s.id])).map((s) => {
    const now = limitsOf(s) || [], row = el("tr", {}, el("td", {}, `${sensorName(s)} (${unit(s)})`), ...["Critical below", "Warning below", "Warning above", "Critical above"].map((n, i) =>
      el("td", {}, el("input", { type: "number", step: "any", value: number(s, now[i]), ariaLabel: `${s.label}: ${n}` }))));
    row.sensor = s; return row;
  }));
  $("levels-states").replaceChildren(...state.sensors.filter((s) => s.states.length > 1).map((s) => {
    const r = ruleOf(s) || {}, level = el("select", { ariaLabel: `${s.label}: level` }, ...["No alert", "warning", "critical"].map((x, i) => el("option", { value: i ? x : "", selected: r.level === i }, i ? WORDS[i] : x)));
    const bad = r.state ?? (s.states.find((x) => !/^no\b/i.test(x) && /detected|open|down|not connected|wet|leak|smoke|error/i.test(x)) ?? s.states.find((x) => /^not\b/i.test(x)));
    const which = el("select", { ariaLabel: `${s.label}: state` }, ...s.states.map((x) => el("option", { value: x, selected: x.split(/\s+/).join(" ") === bad?.split(/\s+/).join(" ") }, x)));
    const row = el("tr", {}, el("td", {}, sensorName(s)), el("td", {}, level), el("td", {}, which));
    row.sensor = s; return row;
  }));
  const f = $("sound-form"), pick = (n) => f.querySelector(`[name=${n}]`), { play, sound, repeat, quiet } = shown.sound, sounds = state.speaker.sounds;
  pick("sound").replaceChildren(el("option", { value: "" }, sounds.length ? "the first one" : "none set up"), ...sounds.map((x) => el("option", { value: x.id }, x.label)));
  if (![...pick("repeat").options].some((o) => o.value === String(repeat))) pick("repeat").append(el("option", { value: repeat }, `every ${repeat} minutes`));
  pick("play").value = play; pick("sound").value = sound; pick("repeat").value = repeat; [pick("from").value, pick("to").value] = quiet ? quiet.split("-") : ["", ""];
  const plug = state.sensors.find((s) => s.kind === "nbSpeakerPlugSnr");
  $("sound-note").textContent = `${!sounds.length ? "The NetBotz has no audio alert set up, so nothing can play. " : plug && plug.value !== 1 ? "No speaker is connected now. " : ""}It stops when the problem is over or someone marks the alert as seen. Quiet hours use the clock of the computer that runs the dashboard.`;
  $("levels").showModal();
};
$("levels-cancel").onclick = () => $("levels").close();
$("levels-suggest").onclick = () => {
  for (const row of $("levels-numbers").rows) {
    const s = row.sensor, inputs = [...row.querySelectorAll("input")], ideas = SUGGESTED[s.unit];
    // Dew point shares the temperature unit but not its comfort range.
    if (ideas && !/DewPoint/.test(s.kind) && inputs.every((i) => !i.value)) inputs.forEach((x, i) => { x.value = String(Math.round(convert(s, ideas[i]))); });
  }
};
$("levels-form").onsubmit = (e) => {
  const next = { ...shown.levels };
  for (const row of $("levels-numbers").rows) {
    const s = row.sensor, v = [...row.querySelectorAll("input")].map((x) => (x.value === "" ? null : +x.value)), given = v.filter((x) => x !== null);
    const lows = v.slice(0, 2).filter((x) => x !== null), highs = v.slice(2).filter((x) => x !== null);
    if (given.some((x, i) => i && x < given[i - 1]) || (lows.length && highs.length && Math.max(...lows) >= Math.min(...highs))) {
      e.preventDefault(); $("levels-error").textContent = `${s.label}: the limits must go from lowest to highest.`; return;
    }
    const was = (limitsOf(s) || [null, null, null, null]).map((x) => (x === null ? null : +x.toFixed(isRate(s) ? 0 : 1)));
    if (String(was) === String(v)) continue; // keep hand-written units and digits
    if (given.length) next[s.id] = v.map((x) => (x === null ? "-" : `${x}${isTemp(s) ? shown.display.temperature : ""}`)).join(" "); else delete next[s.id];
  }
  for (const row of $("levels-states").rows) {
    const [level, which] = row.querySelectorAll("select");
    if (level.value) next[row.sensor.id] = `${level.value} ${which.value.split(/\s+/).join(" ")}`; else delete next[row.sensor.id];
  }
  const pick = (n) => $("sound-form").querySelector(`[name=${n}]`).value, from = pick("from"), to = pick("to");
  if (!from !== !to) { e.preventDefault(); $("levels-error").textContent = "Quiet hours need both times, or neither."; return; }
  shown.sound = { play: pick("play"), sound: pick("sound"), repeat: +pick("repeat"), quiet: from ? `${from}-${to}` : "" };
  shown.levels = next; render();
};

// ---- Closer look ----
let detail = null;
function openDetail(id) {
  const one = id === "motion" ? null : sensor(id);
  for (const n of [2, 3]) $("detail").classList.toggle(`hue${n}`, !!one && hue(one) === n);
  detail = { id, start: state.now - $("hours").value * HOUR, end: state.now };
  $("detail-title").textContent = id === "motion" ? "Motion" : sensorName(sensor(id) || { label: id });
  $("detail").showModal(); drawDetail();
}
async function drawDetail() {
  const { id, start, end } = detail, mine = detail, s = id === "motion" ? null : sensor(id);
  const preset = (text, ms) => el("button", { onclick: () => { detail = { id, start: state.now - ms, end: state.now }; drawDetail(); } }, text);
  const shift = (text, by) => el("button", { onclick: () => { const d = (end - start) * by; const e = Math.min(state.now, end + d); detail = { id, start: e - (end - start), end: e }; drawDetail(); } }, text);
  $("detail-ranges").replaceChildren(shift("◀ Earlier", -0.75), shift("Later ▶", 0.75), preset("Hour", HOUR), preset("8 hours", 8 * HOUR), preset("Day", DAY), preset("Week", 7 * DAY), preset("Month", 30 * DAY), preset("Year", 365 * DAY));
  $("detail-range").textContent = `${when(start)} to ${when(end)}`;
  const query = `start=${Math.round(start)}&end=${Math.round(end)}`, width = Math.max(280, $("detail-body").clientWidth);
  try {
    if (!s) {
      const data = await call(`api/motion?${query}`);
      if (mine !== detail) return;
      $("detail-body").replaceChildren(el("p", {}, motionSummary(data)), motionStrip(data, width), motionPictures(data.events, 200), motionTable(data.events));
      return;
    }
    if (s.kind === "nbLinkStatusSnr" && state.network) {
      const both = await Promise.all(["received", "sent"].map((k) => history(`snmp.${k}`)(Math.round(start), Math.round(end))));
      if (mine !== detail) return;
      $("detail-body").replaceChildren(el("div", { className: "facts" }, ...networkFacts()), ...["received", "sent"].flatMap((k, i) => {
        const r = sensor(`snmp.${k}`), st = both[i].stats;
        return !r ? [] : [el("h3", {}, r.label), el("p", { className: "sub" }, st ? `Average ${rate(st.avg)}, highest ${rate(st.max)}` : ""),
          lineChart(r, both[i], width, 220, (a, b) => { detail = { id, start: a, end: b }; drawDetail(); }), csv(r.id, query)];
      }));
      return;
    }
    if (!isNumeric(s)) {
      const data = await call(`api/history?sensor=${encodeURIComponent(id)}&${query}`);
      if (mine !== detail) return;
      const rows = [...data.points].reverse().map(([t, v]) => el("tr", {}, el("td", {}, when(t)), el("td", {}, show(s, v))));
      const tests = s.kind === "nbSpeakerPlugSnr" ? [el("h3", {}, "Tests from this dashboard"), state.speaker.tests.length ? el("table", {}, el("tbody", {}, ...state.speaker.tests.map((x) => el("tr", {}, el("td", {}, when(x.ms)), el("td", {}, x.label))))) : el("p", {}, "None yet."), el("h3", {}, "Connection")] : [];
      $("detail-body").replaceChildren(...tests, ...(data.truncated ? [el("p", {}, `Showing the latest ${rows.length} changes. Download the CSV for all of them.`)] : []), csv(id, query), el("table", {}, el("tbody", {}, ...rows)));
      return;
    }
    const data = await history(id)(Math.round(start), Math.round(end));
    if (mine !== detail) return;
    const st = data.stats, stat = (n, v) => el("div", {}, el("div", { className: "sub" }, n), el("div", { className: "big" }, show(s, v)));
    const rows = data.points.slice(-300).reverse().map(([t, v]) => el("tr", {}, el("td", {}, when(t)), el("td", {}, show(s, v))));
    $("detail-body").replaceChildren(
      ...(st ? [el("div", { className: "stats" }, stat("Lowest", st.min), stat("Average", st.avg), stat("Highest", st.max))] : []),
      lineChart(s, data, width, Math.min(420, Math.max(240, innerHeight * 0.45)), (a, b) => { detail = { id, start: a, end: b }; drawDetail(); }),
      el("p", { className: "sub" }, "Drag across the graph to zoom in."), csv(id, query),
      el("details", {}, el("summary", {}, "Show as table"), el("div", { className: "scroll" }, el("table", {}, el("tbody", {}, ...rows)))));
  } catch (e) { $("detail-body").replaceChildren(el("p", {}, `Could not load: ${e.message}`)); }
}
const csv = (id, query) => el("p", {}, el("a", { href: `api/export.csv?sensor=${encodeURIComponent(id)}&${query}`, download: "netbotz-history.csv" }, "Download this range as CSV"));

// ---- Configuration of the NetBotz itself ----
const post = (path, body) => call(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: AbortSignal.timeout(90000) });
const OUTCOMES = { confirmed: "Saved. The NetBotz confirmed the change.", "password not checked": "Saved. The NetBotz never shows passwords, so the new one could not be checked. Send a test to be sure.", "not confirmed": "Sent, but not confirmed. Reload in a few minutes to check.",
  rejected: "The NetBotz refused this change.", unknown: "The connection broke after sending, so we do not know whether it was saved. Reload to check before trying again." };
$("config-open").onclick = () => { if (!state) return; $("config-title").textContent = `Configure ${$("title").textContent}`; $("config-body").replaceChildren(el("p", {}, "Reading the settings…")); $("config").showModal(); loadConfig(); };
async function loadConfig(name, message) {
  try { const data = await post("api/config/read", {}); if ($("config").open) showConfig(data, name, message); }
  catch (x) { $("config-body").replaceChildren(el("p", { className: "say", role: "alert" }, `${message ? message + " " : ""}Could not read the settings: ${x.message}`), el("button", { type: "button", onclick: () => loadConfig() }, "Try again")); }
}
const word = (v) => (v === true ? "On" : v === false ? "Off" : inUnits(v || "(empty)"));
function showConfig(data, saved, message) {
  const sections = Object.entries(data.sections).map(([name, s]) => configSection(name, s, name === saved ? message : "", data.known));
  const net = el("fieldset", {}, el("legend", {}, "Network"), ...data.network.map((n) => el("div", { className: "field" }, el("span", {}, n.label), el("span", {}, n.value || "–"))),
    el("p", { className: "sub" }, "Shown only. A wrong address here could cut the NetBotz off, so change it in Advanced View."));
  const titles = Object.fromEntries(Object.entries(data.sections).flatMap(([n, s]) => [[n, s.title], ...s.fields.map((f) => [`${n}.${f.key}`, f.label])]));
  const log = data.changes.map((c) => el("tr", {}, el("td", {}, when(c.ms)), el("td", {}, titles[c.section] || c.section),
    el("td", {}, ...Object.keys(c.wanted).filter((k) => c.wanted[k] !== c.before[k]).map((k) => el("div", {}, `${titles[`${c.section}.${k}`] || k}: `, el("span", { className: "old" }, word(c.before[k])), ` ${word(c.wanted[k])}`))), el("td", { className: "sub" }, c.outcome)));
  $("config-body").replaceChildren(configTabs("settings"), ...sections, ...(data.network.length ? [net] : []),
    el("details", {}, el("summary", {}, "Changes made from this dashboard"), log.length ? el("div", { className: "scroll" }, el("table", {}, el("tbody", {}, ...log))) : el("p", {}, "None yet.")));
}
function configSection(name, s, message, known = {}) {
  const box = el("fieldset", {}, el("legend", {}, s.title)), say = el("p", { className: "say", role: "status" }, message || "");
  if (s.problem) { box.append(el("p", {}, `Cannot be changed here: ${s.problem}.`)); return box; }
  const inputs = Object.fromEntries(s.fields.map((f) => [f.key, f.kind === "bool" ? el("input", { type: "checkbox", checked: s.values[f.key] }) : el("input", { type: f.kind === "port" ? "number" : "text", placeholder: f.kind === "community" && !known[f.key] ? "Empty keeps the one it has" : "", value: f.kind === "community" ? known[f.key] || "" : s.values[f.key], maxLength: 200, autocomplete: "off", spellcheck: false })]));
  const now = () => Object.fromEntries(s.fields.map((f) => [f.key, f.kind === "bool" ? inputs[f.key].checked : f.kind === "community" && inputs[f.key].value.trim() === (known[f.key] || "") ? "" : inputs[f.key].value.trim()]));
  const review = el("button", { type: "button" }, "Review changes");
  const form = el("div", {}, ...s.fields.map((f) => field(f.label, inputs[f.key], "", `config.${name}.${f.key}`)), el("div", { className: "row" }, review));
  if (name === "snmp") form.prepend(el("p", { className: "known" }, known.read_community ? "The NetBotz never shows its communities. The read community here is the one this dashboard uses." : "The NetBotz never shows its communities. An empty box keeps the one it has."));
  box.append(form, say);
  review.onclick = () => {
    const values = now(), changed = s.fields.filter((f) => values[f.key] !== s.values[f.key]);
    if (!changed.length) { say.textContent = "Nothing was changed."; return; }
    say.textContent = "";
    const off = state.appliance.clock_offset_ms, jump = name === "ntp" && values.enable && (off === null || Math.abs(off) > 60000), risky = jump || s.restarts;
    const sure = el("input", { type: "checkbox" }), apply = el("button", { type: "button", className: "primary", disabled: risky }, "Save to the NetBotz"), back = el("button", { type: "button" }, "Back");
    sure.onchange = () => { apply.disabled = !sure.checked; };
    const list = el("div", {}, el("p", {}, "These settings will change:"), el("table", {}, el("tbody", {}, ...changed.map((f) => el("tr", {}, el("td", {}, f.label), el("td", { className: "old" }, f.kind === "community" ? known[f.key] || "(hidden)" : word(s.values[f.key])), el("td", {}, word(values[f.key])))))),
      ...(s.restarts ? [el("label", { className: "field" }, "The NetBotz will restart itself. It is away for about five minutes, and this page shows no new readings meanwhile. Continue", sure)] : jump ? [el("label", { className: "field" }, `The clock of the NetBotz ${off === null ? "could not be checked" : `is off by ${Math.round(Math.abs(off) / 60000)} minutes`}. Correcting it by a lot has once made its web server hang until the power was turned off and on. Continue anyway`, sure)] : []),
      el("div", { className: "row" }, apply, back));
    form.replaceWith(list);
    back.onclick = () => { list.replaceWith(form); say.textContent = ""; };
    apply.onclick = async () => {
      apply.disabled = back.disabled = true; say.textContent = name === "snmp" ? "Saving and checking. This can take half a minute…" : "Saving and checking. This can take ten seconds…";
      try { const r = await post("api/config/save", { section: name, version: s.version, values }); await loadConfig(name, (OUTCOMES[r.outcome] || r.outcome) + (s.restarts && r.outcome !== "rejected" ? " It restarts itself in about a minute." : "")); }
      catch (x) {
        // Without an answer from the dashboard the change may have been made.
        if (!x.code) { say.textContent = "The dashboard did not answer, so we do not know whether it was saved. Close this, and open it again to check."; return; }
        say.textContent = `Not saved: ${x.message}`; back.disabled = false;
      }
    };
  };
  return box;
}

// ---- Main loop ----
function health() {
  const a = state.appliance;
  $("health").className = a.ok ? "ok" : "bad";
  $("health").textContent = onOverview() && !a.ok ? a.error[0].toUpperCase() + a.error.slice(1) : a.ok ? `Live, updated ${clock(a.last_ok)}` : `Not updating: ${a.error || "no recent data"}${a.last_ok ? `. Last data ${when(a.last_ok)}` : ""}`;
  if (!editing) notice(state.settings.error ? `${state.settings.error}. Showing the last good settings.` : "");
}
let loadedBuild = null;
async function loop() {
  try {
    const first = !state;
    state = await call("api/status");
    loadedBuild ??= state.build;
    // The dashboard was updated: this page's code may not fit it any more.
    if (state.build !== loadedBuild && !editing && !document.querySelector("dialog[open]")) return location.reload();
    if (!editing && (first || state.settings.version !== base || !Object.keys(state.settings.layout).length)) applySaved();
    health(); drawUnits(); render();
  } catch (e) { $("health").className = "bad"; $("health").textContent = `Dashboard unreachable: ${e.message}`; }
  setTimeout(loop, 5000);
}
$("hours").addEventListener("change", () => state && render());
let resized; addEventListener("resize", () => { clearTimeout(resized); resized = setTimeout(() => { if (!state) return; render(); if (editing) { setEditing(false); setEditing(true); } }, 200); });
loop();
