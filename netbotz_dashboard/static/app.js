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

// ---- Sensors ----
const isNumeric = (s) => !s.states.length;
const isTemp = (s) => /degc|celsius/i.test(s.unit);
function unit(s) {
  if (isTemp(s)) return "°" + shown.display.temperature;
  if (/pct|percent/i.test(s.unit)) return "%";
  return s.unit;
}
const convert = (s, v) => (v !== null && isTemp(s) && shown.display.temperature === "F" ? v * 9 / 5 + 32 : v);
function show(s, v) {
  if (v === null || v === undefined) return "No reading";
  if (!isNumeric(s)) return s.states[v] ?? String(v);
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

// ---- Camera ----
function orient(img) {
  const { rotate, flip } = shown.camera;
  img.className = rotate === "90" || rotate === "270" ? "side" : "";
  img.style.transform = `${{ none: "", horizontal: "scaleX(-1) ", vertical: "scaleY(-1) " }[flip]}rotate(${rotate}deg)`;
  return img;
}
function cameraWidget(w) {
  const img = el("img", { alt: "Live camera" }), error = el("p", { hidden: true });
  const pick = el("select", { ariaLabel: "Camera" }), size = el("select", { ariaLabel: "Picture size" });
  w.body.append(el("div", { className: "frame" }, img, error));
  w.title.after(el("div", { className: "row" }, pick, size));
  let camera = null, alive = true;
  const choose = () => {
    camera = state.cameras.find((c) => c.id === pick.value) || state.cameras[0];
    size.replaceChildren(...(camera?.resolutions || []).map((r) => el("option", { value: r, selected: r === "640x480" }, r)));
  };
  pick.addEventListener("change", choose);
  w.update = () => {
    orient(img);
    if (pick.options.length !== state.cameras.length) {
      pick.replaceChildren(...state.cameras.map((c) => el("option", { value: c.id }, c.label)));
      choose();
    }
    pick.hidden = state.cameras.length < 2;
  };
  w.close = () => { alive = false; if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src); };
  (async function loop() {
    while (alive) {
      let wait = shown.camera.refresh * 1000;
      if (camera && !document.hidden) {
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
const L = 46, R = 12, T = 10, B = 24;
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
  for (let v = lo; v <= hi + step / 2; v += step) g.append(svg("line", { class: "grid", x1: L, x2: W - R, y1: y(v), y2: y(v) }), svg("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, String(+v.toFixed(2))));
  timeAxis(g, start, end, x, H - B, W);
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
    tip.textContent = `${p[1] === null ? "No reading" : p[1].toFixed(1) + " " + unit(s)} · ${when(t)}`;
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
function titleOf(key) {
  const [type, id] = key.split(":");
  if (type === "camera") return "Camera";
  if (type === "status") return "All sensors";
  if (type === "motion") return "Motion";
  if (type === "sample") return SAMPLES[id]?.label || id;
  const s = sensor(id);
  return s ? sensorName(s) : id;
}
const range = () => { const end = state.now; return [end - $("hours").value * HOUR, end]; };
const since = (ms) => { const p = parts(ms); return dateOf(p) === dateOf(parts(state.now)) ? timeOf(p) : dateOf(p); };
function valueInto(w, s) {
  w.node.classList.toggle("alerting", !!s.alerting);
  const top = el("div", { className: "top" }, el("div", { className: "big" }, show(s, s.value)),
    el("div", { className: s.alerting ? "sub alert" : "sub" }, s.alerting ? "Alerting" : s.changed_ms ? `since ${since(s.changed_ms)}` : ""));
  if (!w.spark) { w.spark = el("div", { className: "spark" }); w.body.replaceChildren(el("div", { className: "reading" }, top, w.spark)); }
  else w.body.firstChild.firstChild.replaceWith(top);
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
async function trendInto(w, id) {
  const mark = $("hours").value;
  if (w.busy || (w.mark === mark && Date.now() - w.drawn < 60000)) return;
  w.busy = true;
  try { w.spark.replaceChildren(sparkline(await history(id)(...range()))); w.mark = mark; w.drawn = Date.now(); }
  catch (e) { console.warn("trend line", e.message); }
  finally { w.busy = false; }
}
async function chartInto(w, s, load) {
  const mark = `${$("hours").value}|${w.body.clientWidth}|${w.body.clientHeight}|${JSON.stringify(shown.display)}`;
  if (w.busy || (w.mark === mark && (Date.now() - w.drawn < 30000 || w.body.matches(":hover")))) return;
  w.busy = true;
  try {
    const data = await load(...range());
    const box = w.body;
    box.replaceChildren(lineChart(s, data, Math.max(260, box.clientWidth), matchMedia("(max-width:820px)").matches ? 200 : Math.max(110, box.clientHeight - 2)));
    w.mark = mark; w.drawn = Date.now();
  } catch (e) { if (!w.drawn) w.body.replaceChildren(el("p", { className: "sub" }, `Could not load: ${e.message}`)); }
  finally { w.busy = false; }
}
const history = (id) => (a, b) => call(`api/history?sensor=${encodeURIComponent(id)}&start=${a}&end=${b}`);
function build(key) {
  const [type, id] = key.split(":");
  const body = el("div", { className: "body" }), title = el("h2"), node = el("section", { className: "widget" }, title, body);
  const w = { node, body, title, update() {} };
  const clickable = type === "motion" || type === "value" || type === "chart";
  title.append(clickable ? el("button", { title: "Open a closer look", onclick: () => !editing && openDetail(type === "motion" ? "motion" : id) }, titleOf(key)) : titleOf(key));
  if (type === "camera") cameraWidget(w);
  else if (type === "status") w.update = () => {
    const list = [...state.sensors].sort((a, b) => b.alerting - a.alerting || (a.value === null) - (b.value === null) || a.label.localeCompare(b.label));
    body.replaceChildren(el("table", {}, el("tbody", {}, ...list.map((s) => el("tr", { className: s.value === null ? "off" : "" }, el("td", {}, (s.alerting ? "▲ " : "") + sensorName(s)), el("td", {}, show(s, s.value)))))));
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
    if (!s) return (w.spark = null), body.replaceChildren(el("p", { className: "sub" }, "This sensor has not been seen. It appears here once it is connected."));
    if (type === "chart") return chartInto(w, s, history(id));
    if (!w.spark) body.replaceChildren();
    valueInto(w, s);
    if (isNumeric(s)) trendInto(w, id);
  };
  return w;
}

// ---- Layout ----
function automatic() {
  const live = state.sensors.filter((s) => isNumeric(s) && s.value !== null), out = {};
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
const narrow = () => matchMedia("(max-width:820px)").matches;
function position() {
  const keys = Object.keys(layout).sort((a, b) => layout[a][1] - layout[b][1] || layout[a][0] - layout[b][0]);
  for (const k of keys) {
    const [c, r, w, h] = layout[k], node = widgets.get(k).node;
    node.style.gridColumn = narrow() ? "1" : `${c} / span ${w}`;
    node.style.gridRow = narrow() ? "auto" : `${r} / span ${h}`;
    node.style.order = narrow() ? keys.indexOf(k) : 0;
  }
}
function render() {
  document.title = $("title").textContent = shown.display.title;
  if (shown.display.theme === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = shown.display.theme;
  const keys = Object.keys(layout);
  for (const [k, w] of widgets) if (!(k in layout)) { w.close?.(); w.node.remove(); widgets.delete(k); }
  for (const k of keys) if (!widgets.has(k)) { const w = build(k); widgets.set(k, w); $("grid").append(w.node); if (editing) decorate(k); }
  position();
  for (const w of widgets.values()) w.update();
}
function applySaved() {
  shown = structuredClone({ display: state.settings.display, camera: state.settings.camera });
  base = state.settings.version;
  const saved = state.settings.layout;
  layout = Object.keys(saved).length ? structuredClone(saved) : automatic();
}

// ---- Editing ----
function decorate(key) {
  const w = widgets.get(key), node = w.node;
  node.tabIndex = 0;
  node.setAttribute("aria-label", `${titleOf(key)}. Arrow keys move, Shift and arrows resize, Delete removes.`);
  w.extra = [el("button", { className: "remove", ariaLabel: `Remove ${titleOf(key)}`, onclick: () => removeWidget(key) }, "✕"), el("div", { className: "sizer" })];
  node.append(...w.extra);
  w.down = (e) => {
    if (narrow() || e.button || e.target.closest("button.remove, select")) return;
    e.preventDefault(); node.focus({ preventScroll: true });
    const size = e.target === w.extra[1], origin = layout, first = [...layout[key]], grid = $("grid").getBoundingClientRect();
    const cw = (grid.width - 32 + 12) / COLUMNS, x0 = e.pageX, y0 = e.pageY;
    node.setPointerCapture(e.pointerId); node.classList.add("moving");
    const move = (m) => {
      const dx = Math.round((m.pageX - x0) / cw), dy = Math.round((m.pageY - y0) / 72);
      change(key, size ? [first[0], first[1], first[2] + dx, first[3] + dy] : [first[0] + dx, first[1] + dy, first[2], first[3]], true, origin);
    };
    const up = () => {
      node.removeEventListener("pointermove", move); node.classList.remove("moving");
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
}
function removeWidget(key) { const next = { ...layout }; delete next[key]; layout = settle(next); render(); }
function setEditing(on) {
  editing = on;
  document.body.classList.toggle("editing", on);
  $("edit").hidden = on; $("edit-bar").hidden = !on; $("edit-help").hidden = !on;
  $("edit-help").textContent = narrow() ? "Add or remove widgets here. To move and resize them, use a wider screen or turn your phone sideways."
    : "Drag a widget to move it, or drag its corner to resize it. Nothing changes for others until you save.";
  for (const [k, w] of widgets) {
    if (on) decorate(k);
    else if (w.extra) {
      w.extra.forEach((n) => n.remove()); w.extra = null; w.node.removeAttribute("tabindex"); w.node.removeAttribute("aria-label");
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
    state.settings = await call("api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: base, settings: { ...shown, layout } }) });
    setEditing(false); notice(); applySaved(); render();
  } catch (e) {
    notice(e.code === 409 ? "Not saved: the settings changed while you were editing. Press Cancel to load them, then make your changes again." : `Not saved: ${e.message}`);
  } finally { $("save").disabled = false; }
};
$("add").onclick = () => {
  const real = ["camera", "status", ...(hasMotion() ? ["motion"] : []), ...state.sensors.flatMap((s) => [`value:${s.id}`, ...(isNumeric(s) ? [`chart:${s.id}`] : [])])];
  const button = (key, text) => el("button", { onclick: () => {
    const [type, id] = key.split(":"), bottom = Math.max(0, ...Object.values(layout).map((p) => p[1] + p[3] - 1));
    const size = { camera: [7, 8], status: [5, 8], motion: [12, 6], chart: [6, 4], value: [3, 2] }[type] || (SAMPLES[id].states ? [3, 3] : [6, 4]);
    layout = settle({ ...layout, [key]: [1, bottom + 1, ...size] });
    render(); $("picker").close(); widgets.get(key).node.scrollIntoView({ block: "center" });
  } }, text);
  const label = (k) => titleOf(k) + (k.startsWith("chart:") ? ": graph" : k.startsWith("value:") ? ": current reading" : "");
  $("picker-list").replaceChildren(...real.filter((k) => !(k in layout)).map((k) => button(k, label(k))),
    ...Object.entries(SAMPLES).filter(([t]) => !(`sample:${t}` in layout)).map(([t, d]) => button(`sample:${t}`, `${d.label} (sample; ${d.part})`)));
  $("picker").showModal();
};
$("options").onclick = () => {
  for (const f of $("settings-form").elements) if (f.name) f.value = (f.name in shown.display ? shown.display : shown.camera)[f.name];
  $("settings").showModal();
};
$("zones").replaceChildren(...["browser", ...(Intl.supportedValuesOf?.("timeZone") || [])].map((z) => el("option", { value: z })));
$("settings-form").addEventListener("change", (e) => {
  const { name, value } = e.target;
  if (!e.target.checkValidity()) return;
  if (name === "time_zone" && value !== "browser") {
    try { new Intl.DateTimeFormat("en", { timeZone: value }); } catch { e.target.value = shown.display.time_zone; return; }
  }
  if (name in shown.display) shown.display[name] = value; else shown.camera[name] = name === "refresh" ? +value : value;
  render();
});

// ---- Closer look ----
let detail = null;
function openDetail(id) {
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
    if (!isNumeric(s)) {
      const data = await call(`api/history?sensor=${encodeURIComponent(id)}&${query}`);
      if (mine !== detail) return;
      const rows = [...data.points].reverse().map(([t, v]) => el("tr", {}, el("td", {}, when(t)), el("td", {}, show(s, v))));
      $("detail-body").replaceChildren(...(data.truncated ? [el("p", {}, `Showing the latest ${rows.length} changes. Download the CSV for all of them.`)] : []), csv(id, query), el("table", {}, el("tbody", {}, ...rows)));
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

// ---- Main loop ----
function health() {
  const a = state.appliance;
  $("health").className = a.ok ? "ok" : "bad";
  $("health").textContent = a.ok ? `Live, updated ${clock(a.last_ok)}` : `Not updating: ${a.error || "no recent data"}${a.last_ok ? `. Last data ${when(a.last_ok)}` : ""}`;
  if (!editing) notice(state.settings.error ? `${state.settings.error}. Showing the last good settings.` : "");
}
async function loop() {
  try {
    const first = !state;
    state = await call("api/status");
    if (!editing && (first || state.settings.version !== base || !Object.keys(state.settings.layout).length)) applySaved();
    health(); render();
  } catch (e) { $("health").className = "bad"; $("health").textContent = `Dashboard unreachable: ${e.message}`; }
  setTimeout(loop, 5000);
}
$("hours").addEventListener("change", () => state && render());
let resized; addEventListener("resize", () => { clearTimeout(resized); resized = setTimeout(() => state && render(), 200); });
loop();
