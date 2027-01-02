"use strict";
// ---- The pods, sensors, cameras, and ports of the NetBotz ----
// Part of the Configure dialog. Uses the helpers of alerting.js and app.js.
let devices = null; // the last answer of api/devices/read

async function loadDevices(message) {
  try { devices = await post("api/devices/read", {}); if ($("config").open) showDevices(message); }
  catch (x) { $("config-body").replaceChildren(configTabs("devices"), el("p", { className: "say", role: "alert" }, `${message ? message + " " : ""}Could not read the devices: ${x.message}`), button("Try again", () => loadDevices())); }
}
const connectedTo = (port) => (port.values.type ? (port.types.find((t) => t.id === port.values.type) || { label: "Unknown device" }).label : "Nothing connected");
const nameOfCamera = (c) => (c.values?.label || c.pod || "Camera");

function showDevices(message) {
  const say = el("p", { className: "say", role: "status" }, message || "");
  const line = (x, title, words, edit) => el("div", { className: "native" }, el("div", {}, el("strong", {}, title), el("div", { className: "sub" }, x.problem ? `${x.problem}.` : words)), ...(x.problem ? [] : [button("Edit", () => edit(x))]));
  const box = (title, about, ...lines) => el("fieldset", {}, el("legend", {}, title), el("p", { className: "sub" }, about), ...(lines.length ? lines : [el("p", {}, "None.")]));
  const by = (list) => [...list].sort((a, b) => a.pod.localeCompare(b.pod) || a.label.localeCompare(b.label, undefined, { numeric: true }));
  const hours = (x) => `keeps ${x.values.history / 3600} hours in the NetBotz`;
  $("config-body").replaceChildren(configTabs("devices"), say,
    box("Cameras", "How the picture looks, which motion counts, and what is photographed on an alert.", ...devices.camera.map((c) => line(c, nameOfCamera(c), c.values && `${c.values.disabled ? "Off" : "On"}. ${c.values.watch ? `Watches for motion${c.values.mask.length ? `, ignores ${Math.round(c.values.mask.length * 100 / (c.can.columns * c.can.rows))} % of the picture` : ""}` : "Does not watch for motion"}`, editCamera))),
    box("Ports", "What is plugged into the sensor and output ports. A sensor shows up only after you say here what it is.", ...by(devices.port).map((p) => line(p, p.label, p.values && `${p.pod}. ${connectedTo(p)}`, editPort))),
    box("Sensors", "Their names, and how much history the NetBotz keeps itself.", ...by(devices.sensor).map((s) => line(s, s.label, s.values && `${s.pod}, ${hours(s)}`, editSensor))),
    box("Pods", "Their names, what happens when one is unplugged, and the built-in beeper.", ...devices.pod.map((p) => line(p, p.label, p.values && `If unplugged: ${devices.severities[p.values.severity] ?? "no alert"}`, editPod))));
  if (message) $("config").scrollTop = 0;
}

// Like control() of alerting.js: { node, get }, and get() is null if untouched.
function setting(key, label, kind, value, more = {}) { return control({ id: key, label, kind, help: `device.${key}`, type: "i32", options: [], unit: "", low: 0, high: 0, ...more }, value, null); }
function chosen(key, label, pairs, value) {
  const list = pairs.some(([v]) => String(v) === String(value)) ? pairs : [[value, `${value}`], ...pairs];
  const input = pick(list, value), number = typeof value === "number";
  return { node: field(label, input, "", `device.${key}`), input, get: () => (input.value === String(value) ? null : number ? +input.value : input.value) };
}
function gathered(controls) { return Object.fromEntries(Object.entries(controls).map(([k, c]) => [k, c.get()]).filter(([, v]) => v !== null)); }
function editDevice(title, what, item, controls, parts, more = () => ({})) {
  editor(title, parts, item, what, () => { const values = gathered(controls); return Object.keys(values).length ? { values, ...more(values) } : null; }, AREAS.devices);
}

function editSensor(s) {
  const v = s.values, c = { label: setting("label", "Name", "text", v.label), history: chosen("history", "Keep history for", s.history.map((h) => [h, h === 86400 ? "1 day" : `${h / 3600} hour${h === 3600 ? "" : "s"}`]), v.history) };
  if ("unplugged" in v) c.unplugged = setting("unplugged", "Report when unplugged", "bool", v.unplugged);
  editDevice(s.label, "sensor", s, c, [el("p", { className: "sub" }, `${s.pod}. Its limits and alerts are under Alerting.`), ...Object.values(c).map((x) => x.node)]);
}

function editPod(p) {
  const v = p.values, c = { label: setting("label", "Name", "text", v.label) };
  if ("severity" in v) c.severity = setting("severity", "If unplugged, how serious", "option", v.severity, { options: devices.severities });
  if ("profile" in v) c.profile = chosen("profile", "If unplugged, alert profile", devices.profiles.map((x) => [x.id, x.label]), v.profile);
  const parts = [...(devices.camera.some((x) => x.pod === p.label) ? [el("p", { className: "sub" }, "A new name restarts a camera pod. Its picture can be gone for a few seconds.")] : []), ...Object.values(c).map((x) => x.node)];
  if (v.alarms) {
    const say = el("p", { className: "say", role: "status" });
    const rows = devices.severities.map((name, n) => {
      const sound = pick(p.sounds.map((x, i) => [i, x]), v.alarms[n]);
      const play = button("Play", () => {
        if (sound.value === "0") { tell(say, "Choose a sound first."); return; }
        if (!confirm(`This plays “${p.sounds[sound.value]}” on the NetBotz now. It can be loud. Continue?`)) return;
        play.disabled = true;
        post("api/devices/test", { id: p.id, sound: +sound.value }).then(() => tell(say, "The NetBotz was asked to play it."), (x) => tell(say, `Not played: ${x.message}`)).finally(() => { play.disabled = false; });
      });
      play.ariaLabel = `Play the sound for ${name}`;
      const label = field(name, sound); label.append(play); return { label, sound };
    });
    c.alarms = { get: () => { const now = rows.map((r) => +r.sound.value); return String(now) === String(v.alarms) ? null : now; } };
    parts.push(el("fieldset", {}, el("legend", {}, "Built-in beeper ", ...helpFor("device.alarms", "Built-in beeper")), el("p", { className: "sub" }, "For each severity. It needs no speaker, and repeats every 15 seconds while the problem lasts."), ...rows.map((r) => r.label), say));
  }
  editDevice(p.label, "pod", p, c, parts);
}

function editPort(p) {
  const v = p.values, c = { label: setting("label", "Name", "text", v.label), type: chosen("type", p.output ? "Output type" : "Sensor type", [["", "Nothing"], ...p.types.map((t) => [t.id, t.label])], v.type) };
  const sure = el("input", { type: "checkbox" }), list = p.affected.map((a) => `${a.sensor ? "the sensor" : "its threshold"} “${a.label}”`).join(", ");
  const warn = el("div", { className: "notice", hidden: true }, el("p", {}, `This deletes ${list}, with all settings.`), tie(el("label", { className: "ticks" }, el("span", {}, sure, " Delete it")), sure));
  const tip = el("p", { className: "sub" }, p.output ? "⚠️ An output can switch something on or off as soon as you choose a type." : "NO means normally open, and NC normally closed: the state of the contact when all is well. It is in the papers of the sensor. A new sensor gets a name and limits of its own, which you can change afterwards.");
  c.type.input.onchange = () => { warn.hidden = !p.affected.length || c.type.input.value === v.type; };
  editDevice(p.label, "port", p, c, [el("p", { className: "sub" }, `${p.pod}, ${p.output ? "output" : "input"}`), c.label.node, c.type.node, tip, warn], (values) => {
    if ("type" in values && p.affected.length && !sure.checked) throw new Error("Tick the box first, because the sensor in this port will be deleted");
    return { sure: sure.checked };
  });
}

function editCamera(cam) {
  const v = cam.values, can = cam.can, c = {}, index = (list) => list.map((x, n) => [n, x]);
  const rate = (ms) => (ms >= 1000 ? (ms === 1000 ? "1 a second" : `1 every ${ms / 1000} seconds`) : `${Math.round(1000 / ms)} a second`);
  const add = (key, ...rest) => { c[key] = setting(key, ...rest); return c[key].node; }, choice = (key, ...rest) => { c[key] = chosen(key, ...rest); return c[key].node; };
  const number = (key, label, low, high, unit = "") => add(key, label, "number", v[key], { low, high, unit });
  const box = (title, ...inside) => el("fieldset", {}, el("legend", {}, title), ...inside), more = (title, ...inside) => el("details", {}, el("summary", {}, title), ...inside);
  const on = setting("disabled", "Camera is on", "bool", !v.disabled); c.disabled = { get: () => { const x = on.get(); return x === null ? null : !x; } };
  const gamma = el("input", { type: "number", min: 1, max: 3.55, step: 0.05, value: (1 + v.gamma / 100).toFixed(2) }), gammaWas = gamma.value;
  c.gamma = { get: () => { if (gamma.value === gammaWas) return null; const g = Math.round((parseFloat(gamma.value) - 1) * 100); if (!(g >= 0 && g <= 255)) throw new Error("Gamma: must be from 1 to 3.55"); return g; } };
  const delay = el("input", { type: "number", min: 0, step: "any", value: v.delay / 1000 }), delayWas = delay.value;
  c.delay = { get: () => { if (delay.value === delayWas) return null; const s = parseFloat(delay.value); if (!(s >= 0)) throw new Error("Wait before the first: enter a number"); return Math.round(s * 1000); } };
  const view = pick([["true", "The whole picture"], ["false", "A part of it, larger"]], String(v.wide));
  c.wide = { get: () => (view.value === String(v.wide) ? null : view.value === "true") };
  const slide = (key, label, end) => { const i = el("input", { type: "range", min: -end, max: end, step: 16, value: v[key] }); c[key] = { get: () => (+i.value === v[key] ? null : +i.value), input: i }; return field(label, i, "", `device.${key}`); };
  const part = el("div", {}, slide("pan_x", "Left or right", can.pan_x), slide("pan_y", "Up or down", can.pan_y)), fix = () => { part.hidden = view.value === "true"; }; view.onchange = fix; fix();
  const light = chosen("light", "Lighting", index(can.lights.map((l) => l.label)), v.light); c.light = light;
  const colors = el("div", {}, number("red", "Red", 0, 254), number("blue", "Blue", 0, 254)), own = () => { colors.hidden = light.input.value !== "1"; }; light.input.onchange = own; own();
  const red = c.red.get, blue = c.blue.get; c.red.get = () => (colors.hidden ? null : red()); c.blue.get = () => (colors.hidden ? null : blue());
  const mask = maskEditor(cam); c.mask = mask;
  // How much the alert pictures need
  const sum = el("p", { className: "sub" }), shots = box("Pictures for alerts", el("p", { className: "sub" }, "Taken when a threshold that names this camera is crossed. Motion can be one of them."),
    choice("mode", "Size", index(can.modes), v.mode), choice("quality", "Quality", index(can.qualities), v.quality), choice("interval", "How many", devices.intervals.map((ms) => [ms, rate(ms)]), v.interval),
    number("after", "Seconds after the alert", 0, can.longest || 1800), number("before", "Seconds before the alert", 0, can.longest || 1800), field("Wait before the first", delay, "seconds", "device.delay"), sum);
  const count = () => {
    const now = (k) => { try { return c[k].get() ?? v[k]; } catch { return 0; } }, size = can.sizes[now("quality")]?.[now("mode")], ms = now("interval");
    const early = Math.round(now("before") * 1000 / ms), all = early + Math.round(now("after") * 1000 / ms), mb = (n) => (n * size / 1048576).toFixed(1);
    sum.textContent = `${all} pictures, about ${mb(all)} of ${can.total / 1048576} MB.${early ? ` ${early} of them from before the alert, about ${mb(early)} of ${can.early / 1048576} MB.` : ""}${all * size > can.total || early * size > can.early ? " ⚠️ That is too much." : ""}`;
  };
  shots.addEventListener("input", count); count();
  const plan = scheduleGrid(v.schedule), planWas = plan.get(); c.schedule = { get: () => (plan.get() === planWas ? null : plan.get()) };
  editDevice(nameOfCamera(cam), "camera", cam, c, [
    add("label", "Name", "text", v.label), on.node, el("details", {}, el("summary", {}, "Schedule: ", plan.words, " ", ...helpFor("device.schedule", "Schedule")), plan.node),
    box("Motion", add("watch", "Watch for motion", "bool", v.watch), number("sensitivity", "Ignore small changes", 1, 15), number("area", "Smallest area", 1, 15), add("outline", "Draw a line around motion", "bool", v.outline), mask.node),
    box("Picture", number("brightness", "Brightness", 0, 255), field("Gamma", gamma, "", "device.gamma"), light.node, colors, add("flip", "Turn upside down", "bool", v.flip), choice("stamp", "Date and time", index(can.stamps), v.stamp), field("View", view, "", "device.wide"), part),
    shots,
    more("Limits for live viewers", number("max_percent", "Share of the frame rate", 1, 100, "percent"), choice("max_mode", "Largest picture", index(can.modes), v.max_mode)),
  ]);
}

// The live picture with a grid. Drawing over squares makes the camera ignore them.
function maskEditor(cam) {
  const { columns, rows } = cam.can, squares = new Set(cam.values.mask), was = String([...squares].sort((a, b) => a - b));
  const canvas = el("canvas", { width: columns * 16, height: rows * 16, role: "img" }), pen = canvas.getContext("2d"), img = el("img", { alt: "Live camera" }), words = el("p", { className: "sub", role: "status" });
  let from = null, to = null, erase = false;
  const box = () => ({ x: Math.min(from.x, to.x), y: Math.min(from.y, to.y), w: Math.abs(from.x - to.x) + 1, h: Math.abs(from.y - to.y) + 1 });
  const draw = () => {
    pen.clearRect(0, 0, canvas.width, canvas.height);
    for (const s of squares) { const x = (s % columns) * 16, y = Math.floor(s / columns) * 16; pen.fillStyle = "#e0303080"; pen.fillRect(x, y, 16, 16); pen.strokeStyle = "#ffffff90"; pen.beginPath(); pen.moveTo(x + 4, y + 4); pen.lineTo(x + 12, y + 12); pen.moveTo(x + 12, y + 4); pen.lineTo(x + 4, y + 12); pen.stroke(); }
    if (from) { const b = box(); pen.lineWidth = 2; pen.strokeStyle = erase ? "#ffffff" : "#ffd000"; pen.strokeRect(b.x * 16 + 1, b.y * 16 + 1, b.w * 16 - 2, b.h * 16 - 2); pen.lineWidth = 1; }
    words.textContent = squares.size ? `${Math.round(squares.size * 100 / (columns * rows))} % of the picture is ignored.` : "Motion is noticed in the whole picture.";
    canvas.ariaLabel = `Areas to ignore. ${words.textContent}`;
  };
  const at = (e) => { const r = canvas.getBoundingClientRect(), fit = (v, n) => Math.max(0, Math.min(n - 1, Math.floor(v * n))); return { x: fit((e.clientX - r.left) / r.width, columns), y: fit((e.clientY - r.top) / r.height, rows) }; };
  canvas.onpointerdown = (e) => { if (e.button) return; e.preventDefault(); canvas.setPointerCapture(e.pointerId); from = to = at(e); erase = squares.has(from.y * columns + from.x); draw(); };
  canvas.onpointermove = (e) => { if (from) { to = at(e); draw(); } };
  canvas.onpointerup = () => { if (!from) return; const b = box(); for (let y = b.y; y < b.y + b.h; y++) for (let x = b.x; x < b.x + b.w; x++) erase ? squares.delete(y * columns + x) : squares.add(y * columns + x); from = null; draw(); };
  canvas.onpointercancel = () => { from = null; draw(); };
  const node = el("div", { className: "mask" }, el("div", { className: "sub" }, "Areas to ignore ", ...helpFor("device.mask", "Areas to ignore")), el("p", { className: "sub" }, "Draw over places that move but do not matter, such as a fan or a window. Start on a red square to clear it."),
    el("div", { className: "picture" }, img, canvas), words, el("div", { className: "row" }, button("Ignore nothing", () => { squares.clear(); draw(); }), button("Ignore everything", () => { for (let i = 0; i < columns * rows; i++) squares.add(i); draw(); })));
  draw();
  (async () => {
    await new Promise((r) => setTimeout(r));
    // The review takes the editor off the page, and Back brings it back.
    for (const mine = devices; $("config").open && devices === mine;) {
      if (!node.isConnected) { await new Promise((r) => setTimeout(r, 500)); continue; }
      const next = new Image(); next.src = `camera/${cam.id}.jpg?res=640x480&t=${Date.now()}`;
      try { await next.decode(); img.src = next.src; } catch { /* keep the last one */ }
      await new Promise((r) => setTimeout(r, 3000));
    }
  })();
  return { node, get: () => { const now = [...squares].sort((a, b) => a - b); return String(now) === was ? null : now; } };
}
