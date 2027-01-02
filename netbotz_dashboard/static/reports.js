"use strict";
// ---- The periodic reports of the NetBotz, and the export of history ----
let reports = null; // the last answer of api/reports/read

async function loadReports(message) {
  try { reports = await post("api/reports/read", {}); if ($("config").open) showReports(message); }
  catch (x) { $("config-body").replaceChildren(configTabs("reports"), el("p", { className: "say", role: "alert" }, `${message ? message + " " : ""}Could not read the reports: ${x.message}`), button("Try again", () => loadReports())); }
}
const every = (m) => (m % 1440 === 0 ? `every ${m === 1440 ? "day" : `${m / 1440} days`}` : m % 60 === 0 ? `every ${m === 60 ? "hour" : `${m / 60} hours`}` : `every ${m} minutes`);
function showReports(message) {
  const say = el("p", { className: "say", role: "status" }, message || "");
  const whole = (v, n) => (v.addresses ? v.addresses.join(", ") : v.url_0 !== undefined ? v[`url_${n}`] : `${v[`hostname_${n}`]}, folder ${v[`path_${n}`] || "/"}, file ${v[`fname_${n}`]}`);
  const to = (v) => (v.addresses ? v.addresses.join(", ") : v.hostname_0 ?? v.url_0);
  const line = (r) => el("div", { className: "native" }, el("div", {}, el("strong", {}, r.label), el("div", { className: "sub" }, r.problem ? `${r.problem}.` : r.values.enable ? `On, ${every(r.values.minutes)}, to ${to(r.values)}` : "Off")), ...(r.problem ? [] : [el("div", { className: "row" }, ...(r.values.enable ? [button("Test", (e) => {
    if (!confirm(`This really sends a report now, to ${whole(r.values, 0)}${(r.values.hostname_1 ?? r.values.url_1) ? `, or to ${whole(r.values, 1)} if that cannot be reached` : ""}. Continue?`)) return;
    e.target.disabled = true; tell(say, "Asking the NetBotz to send it…");
    post("api/reports/test", { id: r.id, version: r.version }).then(() => tell(say, "The NetBotz was asked to send it. Check that it arrives: the NetBotz does not tell whether it does."), (x) => tell(say, unsent(x))).finally(() => { e.target.disabled = false; });
  })] : []), button("Edit", () => editReport(r)))]));
  $("config-body").replaceChildren(configTabs("reports"), say, el("p", {}, "The NetBotz can send all its readings by itself, as often as you like. To get readings as a table right now, use Export at the top of the page instead."),
    el("fieldset", {}, el("legend", {}, "Reports"), ...(reports.reports.length ? reports.reports.map(line) : [el("p", {}, "This NetBotz has none.")])));
  if (message) $("config").scrollTop = 0;
}

function editReport(r) {
  const v = r.values, c = {}, help = (key) => `report.${key.replace(/_\d$/, "")}`;
  const add = (key, label, kind, more = {}) => { c[key] = control({ id: key, label, kind, help: help(key), type: "i32", options: [], unit: "", low: 0, high: 0, ...more }, v[key], null); return c[key].node; };
  const choose = (key, label, pairs) => {
    const list = pairs.some(([x]) => x === v[key]) ? pairs : [[v[key], `${v[key]}`], ...pairs], input = pick(list, v[key]);
    c[key] = { input, get: () => (+input.value === v[key] ? null : +input.value) }; return field(label, input, "", help(key));
  };
  const parts = [add("enable", "Send this report", "bool")];
  if (v.addresses) parts.push(add("addresses", "E-mail addresses", "addresses"), ...(reports.mail ? [] : [el("p", { className: "sub" }, "⚠️ No mail server is set. Set one under Alerting first.")]));
  const length = v.minutes % 1440 === 0 ? 1440 : v.minutes % 60 === 0 ? 60 : 1, number = el("input", { type: "number", min: 1, step: "any", value: v.minutes / length }), unit = pick([[1, "minutes"], [60, "hours"], [1440, "days"]], length);
  unit.ariaLabel = "Unit of time"; number.ariaLabel = "Every"; const was = `${number.value} ${unit.value}`;
  c.minutes = { get: () => { if (`${number.value} ${unit.value}` === was) return null; const m = Math.round(parseFloat(number.value) * unit.value); if (!(m >= 1)) throw new Error("Every: enter a number"); return m; } };
  parts.push(group("Every", "report.minutes", "every", number, unit), add("schedule", "Schedule", "schedule"));
  const server = (n) => (v.hostname_0 !== undefined
    ? [add(`hostname_${n}`, "FTP server", "text"), add(`userid_${n}`, "User", "text"), add(`password_${n}`, "Password", "secret"), add(`path_${n}`, "Folder", "text"), add(`fname_${n}`, "File name", "text")]
    : [add(`url_${n}`, "Web address", "text"), add(`userid_${n}`, "User", "text"), add(`password_${n}`, "Password", "secret")]);
  if (!v.addresses) parts.push(el("fieldset", {}, el("legend", {}, "Where to"), ...server(0), ...(v.security !== undefined ? [choose("security", "Encryption", reports.security.map((x, n) => [n, x]))] : []), el("details", {}, el("summary", {}, "If that cannot be reached"), ...server(1))));
  const inside = [choose("sensors", "Sensors", reports.priorities), add("pictures", "Camera pictures", "bool")];
  if (v.graphs !== undefined) {
    const graphs = choose("graphs", "Graphs", [[-1, "None"], ...reports.priorities]), hours = choose("graph_hours", "Graphs show the last", reports.graph_hours.map((h) => [h, h === 1 ? "hour" : `${h} hours`]));
    const fix = () => { hours.hidden = c.graphs.input.value === "-1"; }; c.graphs.input.onchange = fix; fix();
    inside.push(add("maps", "Maps", "bool"), graphs, hours);
  }
  parts.push(el("fieldset", {}, el("legend", {}, "What is inside"), ...inside));
  editor(r.label, parts, r, "report", () => { const values = gathered(c); return Object.keys(values).length ? { values } : null; }, AREAS.reports);
}

// ---- Export ----
$("export-open").onclick = () => {
  if (!state) return;
  const now = state.sensors.filter((s) => s.value !== null), rest = state.sensors.filter((s) => s.value === null);
  const row = (s) => el("label", {}, el("input", { type: "checkbox", value: s.id, checked: s.value !== null }), ` ${sensorName(s)}`);
  $("export-sensors").replaceChildren(...now.map(row), ...(rest.length ? [el("details", {}, el("summary", {}, `Without a reading now (${rest.length})`), ...rest.map(row))] : []));
  const local = (ms) => { const d = new Date(ms); return new Date(ms - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
  const f = $("export-form").elements; f.from.value = local(state.now - $("hours").value * HOUR); f.to.value = local(state.now);
  $("export-say").textContent = ""; $("export").showModal();
};
for (const [id, on] of [["export-all", true], ["export-none", false]]) $(id).onclick = () => { for (const b of $("export-sensors").querySelectorAll("input")) b.checked = on; };
$("export-close").onclick = () => $("export").close();
$("export-form").onsubmit = (e) => {
  e.preventDefault();
  const f = e.target.elements, sensors = [...$("export-sensors").querySelectorAll("input:checked")].map((b) => b.value), from = new Date(f.from.value).getTime(), to = new Date(f.to.value).getTime();
  const problem = !sensors.length ? "Choose at least one sensor." : !(to - from >= 60000) ? "The end must be later than the start." : sensors.length > 200 ? "Choose at most 200 sensors." : "";
  $("export-say").textContent = problem; if (problem) return;
  const zone = f.times.value === "ms" ? "ms" : shown.display.time_zone === "browser" ? Intl.DateTimeFormat().resolvedOptions().timeZone || "utc" : shown.display.time_zone;
  const query = new URLSearchParams([["start", from], ["end", to], ["separator", f.separator.value], ["zone", zone], ["temperature", shown.display.temperature], ...sensors.map((s) => ["sensor", s])]);
  const a = el("a", { href: `api/export-all.csv?${query}`, download: "netbotz-history.csv" }); $("export").append(a); a.click(); a.remove();
  $("export-say").textContent = "Your browser is saving the file.";
};
