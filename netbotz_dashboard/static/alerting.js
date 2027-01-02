"use strict";
// ---- The alerting that the NetBotz does by itself ----
// Part of the Configure dialog. Uses el, post, $, when, shown, and so on of app.js.
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const ALWAYS = "0 0 0 0 0 0 0", FOREVER = 1000000;
const SEVERITY = { info: "Information", warn: "Warning", err: "Error", crit: "Critical", fail: "Failure" };
const INCLUDE = ["If the action asks for it", "Always", "Never"];
let native = null; // the last answer of api/alerting/read

const button = (text, onclick, className = "") => el("button", { type: "button", className, onclick }, text);
// The name of a setting, with its explanation if there is one.
const named = (label, note, help) => el("span", {}, label, " ", ...helpFor(help, label), ...(note ? [el("small", { className: "sub" }, note)] : []));
function field(label, input, note, help) {
  input.ariaLabel = note ? `${label}, ${note}` : label;
  if (HELP[help]) input.setAttribute("aria-description", HELP[help]);
  return tie(el("label", { className: "field" }, named(label, note, help), input), input);
}
const group = (label, help, className, ...inside) => el("div", { className: "field", role: "group", ariaLabel: label }, named(label, "", help), el("span", { className }, ...inside));
const pick = (options, value) => el("select", {}, ...options.map(([v, text]) => el("option", { value: v, selected: String(v) === String(value) }, text)));
const nameOf = (list, id) => (list.find((x) => x.id === id) || { label: `${id} (missing)` }).label;
const sensorOf = (id) => native.sensors.find((s) => s.id === id);
const sensorTitle = (s) => `${s.label.replace(/\s+/g, " ")}${s.pod ? `, ${s.pod}` : ""}${s.connected ? "" : " (not connected)"}`;

// Temperatures are stored in °C. A difference has no zero point to shift.
function measure(p, s) {
  const difference = p.unit === "DiffDegC", temp = difference || (s && isTemp(s) && (p.absolute || p.rate));
  const f = temp && shown.display.temperature === "F", shift = f && !difference && !p.rate ? 32 : 0;
  const low = p.absolute ? s.low : p.rate ? 0 : p.low, high = p.absolute ? s.high : p.rate ? s.high - s.low : p.high;
  const out = (v) => (f ? v * 9 / 5 + shift : v), round = (v) => String(+v.toFixed(p.type === "i32" ? 0 : 2));
  return { out: (v) => round(out(v)), back: (v) => (f ? (v - shift) * 5 / 9 : v), low: low == null ? null : out(low), high: high == null ? null : out(high),
    unit: temp ? `°${shown.display.temperature}` : p.unit === "sec" ? "seconds" : p.absolute || p.rate ? unit(s) : "" };
}

// Each control gives back { node, get }. get() is null while nothing was
// touched, so that rounding on screen never changes a stored value.
function control(p, value, s) {
  const wrap = (input, get, note) => ({ node: field(p.label, input, note, p.help), get });
  const changed = (input, get) => { const first = JSON.stringify(get()); return () => (JSON.stringify(get()) === first ? null : get()); };
  if (p.kind === "bool") { const i = el("input", { type: "checkbox", checked: value }); return wrap(i, changed(i, () => i.checked)); }
  if (p.kind === "number") {
    const m = measure(p, s), i = el("input", { type: "number", step: "any", value: m.out(value) });
    const first = i.value;
    return wrap(i, () => {
      if (i.value === first) return null;
      const v = parseFloat(i.value);
      if (!Number.isFinite(v)) throw new Error(`${p.label}: enter a number`);
      if ((m.low !== null && v < m.low - 0.005) || (m.high !== null && v > m.high + 0.005)) throw new Error(`${p.label}: must be from ${+m.low.toFixed(1)} to ${+m.high.toFixed(1)} ${m.unit}`);
      return m.back(v);
    }, m.unit);
  }
  if (p.kind === "state" || p.kind === "option") { const i = pick((p.kind === "state" ? s.states : p.options).map((x, n) => [n, x]), value); return wrap(i, changed(i, () => +i.value)); }
  if (p.kind === "choice") {
    const have = native.choices[p.choices] || [], options = have.map((x) => [x.id, x.label]);
    if (!have.some((x) => x.id === value)) options.unshift([value, value ? `${value} (missing)` : have.length ? "Choose one" : "None connected"]);
    const i = pick(options, value); return wrap(i, changed(i, () => i.value));
  }
  if (p.kind === "choices") {
    const boxes = [...(native.choices[p.choices] || [])].map((x) => [x.id, el("input", { type: "checkbox", checked: value.includes(x.id) }), x.label]);
    const lost = value.filter((v) => !boxes.some((b) => b[0] === v));
    const get = () => [...lost, ...boxes.filter((b) => b[1].checked).map((b) => b[0])];
    return { node: group(p.label, p.help, "ticks", ...(boxes.length ? boxes.map((b) => el("label", {}, b[1], b[2])) : ["None connected"])), get: changed(null, get) };
  }
  if (p.kind === "schedule") { const g = scheduleGrid(value); return { node: el("details", {}, el("summary", {}, `${p.label}: `, g.words, " ", ...helpFor(p.help, p.label)), g.node), get: changed(null, g.get) }; }
  if (p.kind === "addresses") { const i = el("textarea", { rows: 2, value: value.join("\n"), spellcheck: false }); return wrap(i, changed(i, () => i.value.split(/[\s,;]+/).filter(Boolean)), "One on each line"); }
  if (p.kind === "lines") { const i = el("textarea", { rows: 4, value, spellcheck: false }); return wrap(i, changed(i, () => i.value)); }
  const secret = p.kind === "secret", i = el("input", { type: secret ? "password" : "text", value, autocomplete: secret ? "new-password" : "off", spellcheck: false, maxLength: 500, placeholder: secret ? "Empty keeps the one it has" : "" });
  return wrap(i, changed(i, () => i.value));
}

// A day is 0, or 24 hexadecimal digits: an hour each, and a bit for each
// quarter of it that is off. A click changes a whole hour.
function scheduleGrid(text) {
  const days = text.split(" ").map((d) => (d === "0" ? Array(24).fill(0) : [...d].map((x) => parseInt(x, 16))));
  const words = el("span"), cells = days.map((d) => d.map(() => el("button", { type: "button" })));
  const draw = () => {
    let off = 0;
    days.forEach((d, i) => d.forEach((v, h) => {
      off += v ? 1 : 0;
      const c = cells[i][h]; c.className = v === 15 ? "off" : v ? "part" : "on";
      c.title = c.ariaLabel = `${DAYS[i]} ${h}:00: ${v === 15 ? "off" : v ? "partly off" : "on"}`;
    }));
    words.textContent = off ? "only at some times" : "always on";
  };
  const set = (list) => { const on = list.some(([i, h]) => days[i][h]); list.forEach(([i, h]) => { days[i][h] = on ? 0 : 15; }); draw(); };
  cells.forEach((row, i) => row.forEach((c, h) => { c.onclick = () => set([[i, h]]); }));
  const hours = [...Array(24).keys()], all = (on) => () => { days.forEach((d) => d.fill(on ? 0 : 15)); draw(); };
  const head = el("tr", {}, el("td"), ...hours.map((h) => el("th", {}, el("button", { type: "button", title: `Every day at ${h}:00`, onclick: () => set(days.map((_, i) => [i, h])) }, String(h)))));
  const rows = days.map((_, i) => el("tr", {}, el("th", {}, el("button", { type: "button", title: `All of ${DAYS[i]}`, onclick: () => set(hours.map((h) => [i, h])) }, DAYS[i].slice(0, 3))), ...cells[i].map((c) => el("td", {}, c))));
  draw();
  return { words, get: () => days.map((d) => (d.every((v) => !v) ? "0" : d.map((v) => v.toString(16).toUpperCase()).join(""))).join(" "),
    node: el("div", { className: "schedule" }, el("p", { className: "sub" }, "Filled hours are on. Click an hour, a day, or a column. This uses the clock of the NetBotz."), el("div", { className: "scrollx" }, el("table", {}, el("tbody", {}, head, ...rows))), el("div", { className: "row" }, button("All on", all(true)), button("All off", all(false)))) };
}

async function loadAlerting(message) {
  const body = $("config-body");
  try { native = await post("api/alerting/read", {}); if ($("config").open) showAlerting(message); }
  catch (x) { body.replaceChildren(configTabs("alerts"), el("p", { className: "say", role: "alert" }, `${message ? message + " " : ""}Could not read the alerting: ${x.message}`), button("Try again", () => loadAlerting())); }
}
function configTabs(now) {
  const tab = (id, text, open) => el("button", { type: "button", ariaPressed: String(id === now), onclick: () => { $("config-body").replaceChildren(configTabs(id), el("p", {}, "Reading the settings…")); open(); } }, text);
  return el("div", { className: "row tabs" }, tab("settings", "Settings", () => loadConfig()), tab("alerts", "Alerting", () => loadAlerting()), tab("devices", "Devices", () => loadDevices()), tab("reports", "Reports", () => loadReports()));
}
// The result line may be out of sight on a long page.
const tell = (say, text) => { say.textContent = text; say.scrollIntoView({ block: "center" }); };
// A test that failed on the way may have been sent all the same.
const unsent = (x) => ([400, 403, 409].includes(x.code) ? `Not sent: ${x.message}` : `We do not know whether it was sent (${x.message}). Check before you try again.`);
const sayOutcome = (r) => OUTCOMES[r.outcome] || r.outcome;
// Sends a change, and then shows the list again with what came of it.
// The alerting and the devices tab work alike: where to send a change, how to read
// everything again, and how to go back to the list.
const AREAS = {
  alerting: { path: "api/alerting/", load: (message) => loadAlerting(message), show: () => showAlerting() },
  reports: { path: "api/reports/", load: (message) => loadReports(message), show: () => showReports() },
  devices: { path: "api/devices/", load: (message) => loadDevices(message), show: () => showDevices() },
};
async function sendChange(action, body, say, buttons = [], area = AREAS.alerting) {
  buttons.forEach((b) => { b.disabled = true; }); tell(say, "Saving and checking. This can take ten seconds…");
  try { const r = await post(area.path + action, body); await area.load(sayOutcome(r)); }
  catch (x) {
    buttons.forEach((b) => { b.disabled = false; });
    tell(say, x.code ? `Not saved: ${x.message}` : "The dashboard did not answer, so we do not know whether it was saved. Close this, and open it again to check.");
  }
}

// The server tells temperatures in °C.
const inUnits = (text) => String(text).replace(/^(-?[\d.]+) °C( difference)?$/, (all, v, difference) => (shown.display.temperature === "F" ? `${+(v * 9 / 5 + (difference ? 0 : 32)).toFixed(2)}°F` : `${v}°C`));

// Shows what would change in place of the form, which Back brings back as it was.
async function reviewSave(body, host, say, buttons, area = AREAS.alerting) {
  buttons.forEach((b) => { b.disabled = true; }); tell(say, "Checking…");
  try {
    const plan = await post(`${area.path}save`, { ...body, preview: true }), form = [...host.childNodes], result = el("p", { className: "say", role: "status" });
    say.textContent = "";
    const back = button("Back", () => host.replaceChildren(...form));
    const save = button("Save to the NetBotz", () => sendChange("save", body, result, [save, back], area), "primary");
    host.replaceChildren(el("p", {}, "These settings will change:"), el("table", {}, el("tbody", {}, ...Object.keys(plan.wanted).map((k) => el("tr", {}, el("td", {}, k), el("td", { className: "old" }, inUnits(plan.before[k] || "")), el("td", {}, inUnits(plan.wanted[k] || "(empty)")))))),
      el("div", { className: "row" }, save, back), result);
    $("config").scrollTop = 0; host.scrollIntoView({ block: "nearest" });
  } catch (x) { tell(say, `Not saved: ${x.message}`); }
  buttons.forEach((b) => { b.disabled = false; });
}

function thresholdWords(t) {
  const s = sensorOf(t.sensor), kind = native.kinds.threshold.find((k) => k.id === t.kind), v = t.values;
  if (!s || !kind) return t.kind_label;
  const said = (id) => { const p = kind.params.find((x) => x.id === id), m = measure(p, s); return `${(+m.out(v[id])).toFixed(1).replace(/\.0$/, "")}${/^[°%]/.test(m.unit) ? "" : " "}${m.unit}`; };
  const after = v.duration ? ` for more than ${v.duration} s` : "";
  if ("min" in v && "max" in v) return `Alerts below ${said("min")} or above ${said("max")}`;
  if ("min" in v) return `Alerts below ${said("min")}${after}`;
  if ("max" in v) return `Alerts above ${said("max")}${after}`;
  if ("incsize" in v) return `Alerts if it rises more than ${said("incsize")} in ${v.timewin / 60} min`;
  if ("decsize" in v) return `Alerts if it falls more than ${said("decsize")} in ${v.timewin / 60} min`;
  if ("within" in v) return `Alerts within ${said("within")} of the temperature`;
  if ("error" in v) return `Alerts when ${/Mismatch/.test(t.kind) ? "not " : ""}“${s.states[v.error] ?? v.error}”${after}`;
  return t.kind_label;
}
function actionWords(a) {
  const v = a.values, to = v.notify ? v.notify.join(", ") : v.target ?? v.url_0 ?? v.cust_url_0 ?? v.hostname_0;
  return `${a.kind_label}${to === undefined ? "" : to ? ` to ${to}` : ". No address set"}`;
}
const stepWords = (s) => `${s.actions.map((a) => nameOf(native.action, a)).join(", ") || "Nothing"} after ${s.start} s${s.repeats ? `, again every ${+(s.interval / 60).toFixed(1)} min ${s.repeats >= FOREVER ? "until it is over" : `(${s.repeats}×)`}` : ""}`;

function showAlerting(message) {
  const say = el("p", { className: "say", role: "status" }, message || ""), { threshold, action, profile, mail } = native;
  const line = (title, words, extra, ...buttons) => el("div", { className: "native" }, el("div", {}, el("strong", {}, title), el("div", { className: "sub" }, words), ...extra), el("div", { className: "row" }, ...buttons));
  const open = (what, item) => () => editItem(what, item);
  const problem = (x) => (x.problem ? [el("div", { className: "sub" }, `${x.problem}.`)] : []);
  const state = (t) => (t.values.enabled === undefined ? "" : t.values.enabled ? "On. " : "Off. ");
  const severity = (t) => { const k = native.kinds.threshold.find((x) => x.id === t.kind), p = k && k.params.find((x) => x.id === "sev"); return p ? `. Severity: ${p.options[t.values.sev]}` : ""; };
  const sorted = [...threshold].sort((a, b) => (sensorOf(a.sensor)?.label || "").localeCompare(sensorOf(b.sensor)?.label || "") || a.label.localeCompare(b.label));
  const paused = profile.filter((p) => p.paused_until);
  const pauses = (p) => {
    if (p.paused_until) return button("Resume", () => sendChange("pause", { id: p.id, version: p.version, minutes: 0 }, say));
    const s = pick([["", "Pause…"], [60, "1 hour"], [240, "4 hours"], [1440, "1 day"], [10080, "1 week"]], ""); s.ariaLabel = `Pause ${p.label}`;
    s.onchange = () => { if (s.value) sendChange("pause", { id: p.id, version: p.version, minutes: +s.value }, say, [s]); }; return s;
  };
  const test = (a) => button("Test", (e) => {
    if (!confirm(`This really sends a message now: ${actionWords(a)}${[a.values.url_1, a.values.cust_url_1, a.values.hostname_1].filter(Boolean).map((x) => `, or to ${x} if that cannot be reached`).join("")}. Continue?`)) return;
    e.target.disabled = true; tell(say, "Asking the NetBotz to send it…");
    post("api/alerting/test", { what: "action", id: a.id, version: a.version }).then(() => { tell(say, "The NetBotz was asked to send it. Check that it arrives: the NetBotz does not tell whether it does."); }, (x) => { tell(say, unsent(x)); }).finally(() => { e.target.disabled = false; });
  });
  const box = (title, about, add, ...lines) => el("fieldset", {}, el("legend", {}, title), el("p", { className: "sub" }, about), ...lines, ...(add ? [el("div", { className: "row" }, add)] : []));
  const canTest = (a) => native.kinds.action.find((k) => k.id === a.kind)?.test;
  $("config-body").replaceChildren(configTabs("alerts"), say,
    el("p", {}, "These alerts are made and sent by the NetBotz itself, also when this dashboard is off. They are separate from the dashboard's own warning levels and Slack messages."),
    ...(paused.length ? [el("p", { className: "notice" }, `Paused: ${paused.map((p) => `${p.label} until ${when(p.paused_until)}`).join("; ")}. Nothing is sent meanwhile.`)] : []),
    box("Thresholds", "When a sensor counts as a problem.", button("Add a threshold", () => editItem("threshold", null)),
      ...sorted.map((t) => line(sensorOf(t.sensor) ? sensorTitle(sensorOf(t.sensor)) : t.sensor, `${state(t)}${thresholdWords(t)}${severity(t)}${/^default$/i.test(t.label) ? "" : `. ${t.label}`}`, problem(t), ...(t.problem ? [] : [button("Edit", open("threshold", t))])))),
    box("Alert actions", "What the NetBotz can do about a problem. An action does nothing until a profile uses it.", button("Add an action", () => editItem("action", null)),
      ...action.map((a) => line(a.label, actionWords(a), problem(a), ...(canTest(a) ? [test(a)] : []), ...(a.problem ? [] : [button("Edit", open("action", a))])))),
    box("Alert profiles", "Which actions a threshold starts, and when.", button("Add a profile", () => editProfile(null)),
      ...profile.map((p) => line(p.label + (p.default ? " (default)" : ""), p.sequences.map(stepWords).join("; ") || "No steps: nothing is sent", problem(p), ...(p.problem ? [] : [pauses(p), ...helpFor("profile.pause", "Pause"), button("Edit", () => editProfile(p))])))),
    mailBox(mail, say));
  if (message) $("config").scrollTop = 0;
}

// A page of its own inside the dialog, with Save, Back, and maybe Delete.
function editor(title, parts, item, what, collect, area = AREAS.alerting) {
  const say = el("p", { className: "say", role: "alert" }), buttons = [];
  const save = button("Review changes", () => {
    let body;
    try { body = collect(); } catch (x) { tell(say, x.message); return; }
    if (!body) { tell(say, "Nothing was changed."); return; }
    reviewSave({ what, ...(item ? { id: item.id, version: item.version } : { id: null }), ...body }, $("config-body"), say, buttons, area);
  }, "primary");
  buttons.push(save, button("Back", () => area.show()));
  if (item && !item.default && area === AREAS.alerting) buttons.push(button("Delete", () => { if (confirm(`Delete “${item.label}” from the NetBotz?`)) sendChange("delete", { what, id: item.id, version: item.version }, say, buttons); }, "danger"));
  $("config-body").replaceChildren(el("h3", {}, title), ...parts, el("div", { className: "row" }, ...buttons), say);
  $("config").scrollTop = 0;
}
const nameInput = (value) => el("input", { type: "text", value, maxLength: 64, autocomplete: "off" });

function editItem(what, item) {
  const isThreshold = what === "threshold", kinds = native.kinds[what];
  const name = nameInput(item ? item.label : ""), fields = el("div"), first = [], about = el("p", { className: "sub" });
  let kind = item && kinds.find((k) => k.id === item.kind), sensor = isThreshold && item ? sensorOf(item.sensor) : null, controls = {}, extras = {};
  const fits = (s) => kinds.filter((k) => s.classes.includes(k.needs));
  const draw = () => {
    controls = {}; extras = {}; about.textContent = HELP[`kind.${kind.id}`] || "";
    const values = item ? item.values : Object.fromEntries(kind.params.map((p) => [p.id, p.default]));
    if (!item && isThreshold && sensor) for (const p of kind.params) if (p.absolute && p.kind === "number") values[p.id] = p.id === "min" ? sensor.low : sensor.high;
    const make = (p) => (controls[p.id] = control({ ...p, help: `${what}.${p.id}` }, p.kind === "secret" ? "" : values[p.id], sensor)).node;
    const basic = kind.params.filter((p) => !p.advanced).map(make), advanced = kind.params.filter((p) => p.advanced).map(make);
    if (!isThreshold) {
      const x = { sevlist: ["warn", "err", "crit", "fail"], sched: ALWAYS, incpix: 10, incgraph: false, incmap: false, ...(item ? item.extras : {}) };
      const severities = Object.entries(SEVERITY).map(([id, text]) => [id, el("input", { type: "checkbox", checked: x.sevlist.includes(id) }), text]);
      basic.push(group("For alerts of severity", "action.sevlist", "ticks", ...severities.map((s) => el("label", {}, s[1], s[2]))));
      const was = String(Object.keys(SEVERITY).filter((s) => x.sevlist.includes(s)));
      extras.sevlist = () => { const now = severities.filter((s) => s[1].checked).map((s) => s[0]); return String(now) === was ? null : now; };
      const add = (key, p, list) => { const c = control({ ...p, help: `action.${key}` }, x[key], null); extras[key] = c.get; list.push(c.node); };
      if (kind.includes.canincpix) add("incpix", { kind: "number", label: "Most pictures to include", type: "i32", low: 0, high: 500, unit: "" }, advanced);
      if (kind.includes.canincgraph) add("incgraph", { kind: "bool", label: "Include a graph" }, advanced);
      if (kind.includes.canincmap) add("incmap", { kind: "bool", label: "Include maps" }, advanced);
      add("sched", { kind: "schedule", label: "Schedule" }, advanced);
    }
    fields.replaceChildren(...basic, ...(advanced.length ? [el("details", {}, el("summary", {}, "More options"), ...advanced)] : []),
      ...(/\$\{/.test(JSON.stringify(values)) ? [el("p", { className: "sub" }, "The NetBotz replaces words such as ${SENSORNAME}, ${SENSORVAL}, and ${ALERTTIME} when it sends the message.")] : []));
  };
  if (!item) {
    const choose = el("select", {}), fill = (list) => { choose.replaceChildren(...list.map((k) => el("option", { value: k.id }, k.label.replace(/ Threshold$/, "")))); kind = list[0]; };
    choose.onchange = () => { kind = kinds.find((k) => k.id === choose.value); draw(); };
    if (isThreshold) {
      const able = native.sensors.filter((s) => fits(s).length), which = pick(able.map((s) => [s.id, sensorTitle(s)]), able[0]?.id);
      if (!able.length) { editor("Add a threshold", [el("p", {}, "No sensor here can have one.")], null, what, () => null); return; }
      // Most useful first: a range for numbers, a state for the others
      const order = (s) => fits(s).sort((a, b) => /Range|nbStateMatchThresh/.test(b.id) - /Range|nbStateMatchThresh/.test(a.id));
      which.onchange = () => { sensor = sensorOf(which.value); fill(order(sensor)); draw(); };
      sensor = able[0]; fill(order(sensor)); first.push(field("Sensor", which, "", "threshold.sensor"));
    } else fill([...kinds].sort((a, b) => a.label.localeCompare(b.label)));
    first.push(field("Type", choose, "", `${what}.type`));
  } else first.push(el("p", { className: "sub" }, `${isThreshold && sensor ? `${sensorTitle(sensor)}. ` : ""}${item.kind_label}`));
  draw();
  editor(item ? item.label : isThreshold ? "Add a threshold" : "Add an action", [...first, about, field("Name", name, "", `${what}.name`), fields], item, what, () => {
    if (!name.value.trim()) throw new Error("Enter a name");
    const gather = (from) => Object.fromEntries(Object.entries(from).map(([k, c]) => [k, c()]).filter(([, v]) => v !== null));
    const values = gather(Object.fromEntries(Object.entries(controls).map(([k, c]) => [k, c.get]))), more = gather(extras);
    // What the form showed for a new threshold is what gets stored.
    if (!item && isThreshold) for (const p of kind.params) if (p.absolute && p.kind === "number" && !(p.id in values)) values[p.id] = p.id === "min" ? sensor.low : sensor.high;
    if (item && name.value.trim() === item.label && !Object.keys(values).length && !Object.keys(more).length) return null;
    return { label: name.value, values, ...(isThreshold ? {} : { extras: more }), ...(item ? {} : { kind: kind.id, ...(isThreshold ? { sensor: sensor.id } : {}) }) };
  });
}

function editProfile(item) {
  const name = nameInput(item ? item.label : ""), steps = el("div");
  let list = [];
  const add = (s) => {
    const label = nameInput(s.label), num = (v) => el("input", { type: "number", min: 0, step: "any", value: v }), start = num(s.start), every = num(+(s.interval / 60).toFixed(2));
    const forever = el("input", { type: "checkbox", checked: s.repeats >= FOREVER }), times = num(s.repeats >= FOREVER ? 3 : s.repeats), g = scheduleGrid(s.schedule);
    times.disabled = forever.checked; forever.onchange = () => { times.disabled = forever.checked; };
    const lost = s.actions.filter((a) => !native.action.some((x) => x.id === a)).map((a) => ({ id: a, label: `${a} (missing)` }));
    const ticks = [...native.action, ...lost].map((a) => [a.id, el("input", { type: "checkbox", checked: s.actions.includes(a.id) }), a.label]);
    const include = Object.fromEntries(["pictures", "graphs", "maps"].map((k) => [k, pick(INCLUDE.map((x, n) => [n, x]), s[k])]));
    const whole = (input, what, by = 1) => { const v = Math.round(parseFloat(input.value) * by); if (!Number.isFinite(v)) throw new Error(`${what}: enter a number`); return v; };
    const startWas = start.value, everyWas = every.value, grid = g.get();
    const node = el("fieldset", {}, el("legend", {}, "Step"), field("Name", label, "", "step.name"),
      group("Do this", "step.actions", "ticks list", ...ticks.map((t) => el("label", {}, t[1], t[2]))),
      field("Start after", start, "seconds", "step.start"), field("Repeat until it is over", forever, "", "step.forever"), field("Or repeat this many times", times, "", "step.repeats"), field("Time between repeats", every, "minutes", "step.interval"),
      el("details", {}, el("summary", {}, "More options"), field("Pictures", include.pictures, "", "step.pictures"), field("Graphs", include.graphs, "", "step.graphs"), field("Maps", include.maps, "", "step.maps"), el("h4", {}, "Schedule: ", g.words, " ", ...helpFor("step.sched", "Schedule")), g.node),
      el("div", { className: "row" }, button("Remove this step", () => { list = list.filter((x) => x.node !== node); node.remove(); })));
    const kept = s.actions.filter((a) => a);
    list.push({ node, get: () => {
      const on = ticks.filter((t) => t[1].checked).map((t) => t[0]);
      if (!label.value.trim()) throw new Error("Each step needs a name");
      return { ...(s.key ? { key: s.key } : {}), label: label.value, start: start.value === startWas ? s.start : whole(start, "Start after"), interval: every.value === everyWas ? s.interval : whole(every, "Time between repeats", 60),
        repeats: forever.checked ? Math.max(FOREVER, s.repeats) : whole(times, "Repeat"), actions: [...kept.filter((a) => on.includes(a)), ...on.filter((a) => !kept.includes(a))], schedule: g.get() === grid ? s.schedule : g.get(),
        pictures: +include.pictures.value, graphs: +include.graphs.value, maps: +include.maps.value };
    } });
    steps.append(node);
  };
  const fresh = () => ({ label: `Step ${list.length + 1}`, start: 0, interval: 300, repeats: 0, actions: [], schedule: ALWAYS, pictures: 0, graphs: 0, maps: 0 });
  (item ? item.sequences : [fresh()]).forEach(add);
  editor(item ? item.label : "Add a profile", [field("Name", name, "", "profile.name"), steps, button("Add a step", () => add(fresh()))], item, "profile", () => {
    if (!name.value.trim()) throw new Error("Enter a name");
    const sequences = list.map((s) => s.get());
    if (item && name.value.trim() === item.label && JSON.stringify(sequences.map(Object.entries).map((e) => e.sort())) === JSON.stringify(item.sequences.map(Object.entries).map((e) => e.sort()))) return null;
    return { label: name.value, sequences };
  });
}

function mailBox(mail, say) {
  const box = el("fieldset", {}, el("legend", {}, "Mail server"), el("p", { className: "sub" }, "The NetBotz needs one to send e-mail."));
  if (mail.problem) { box.append(el("p", {}, `${mail.problem}.`)); return box; }
  const text = (value) => el("input", { type: "text", value, maxLength: 200, autocomplete: "off", spellcheck: false }), from = text(mail.values.from);
  const servers = mail.values.servers.map((s) => ({ hostname: text(s.hostname), port: el("input", { type: "number", min: 1, max: 65535, value: s.port ?? "" }), usessl: pick(native.encryption.map((x, n) => [n, x]), s.usessl), user: text(s.user), password: el("input", { type: "password", autocomplete: "new-password", maxLength: 200, placeholder: s.user ? "Empty keeps the one it has" : "" }) }));
  const part = (s) => [field("Server", s.hostname, "", "mail.hostname"), field("Port", s.port, "", "mail.port"), field("Encryption", s.usessl, "", "mail.usessl"), field("User, if it needs a login", s.user, "", "mail.user"), field("Password", s.password, "", "mail.password")];
  const save = button("Review changes", () => {
    reviewSave({ what: "mail", version: mail.version, values: { from: from.value, servers: servers.map((s) => ({ hostname: s.hostname.value, port: s.port.value === "" ? null : +s.port.value, usessl: +s.usessl.value, user: s.user.value, password: s.password.value })) } }, box, note, [save]);
  }, "primary");
  const note = el("p", { className: "say", role: "status" }), address = el("input", { type: "email", placeholder: "you@example.com", ariaLabel: "Address for a test e-mail" });
  const test = button("Send a test e-mail", () => {
    test.disabled = true; tell(note, "Asking the NetBotz to send it…");
    post("api/alerting/test", { what: "mail", address: address.value }).then(() => { tell(note, "The NetBotz was asked to send it. Check that it arrives: the NetBotz does not tell whether it does."); }, (x) => { tell(note, unsent(x)); }).finally(() => { test.disabled = false; });
  });
  box.append(field("From address", from, "", "mail.from"), ...part(servers[0]), el("details", {}, el("summary", {}, "Backup server"), ...part(servers[1])), el("div", { className: "row" }, save), el("div", { className: "row" }, address, test, ...helpFor("mail.test", "Send a test e-mail")), el("p", { className: "sub" }, "The test uses the saved settings."), note);
  return box;
}
