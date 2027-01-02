"use strict";
// ---- The alerts that the NetBotz itself raised ----
// Opened from the Alerts list. Uses the helpers of alerting.js and app.js.
let raised = null, openAlert = null, players = [], alertsTimer = 0;

async function loadRaised(message) {
  clearTimeout(alertsTimer);
  try { raised = (await call("api/netbotz-alerts")).alerts; if ($("raised").open) showRaised(message); }
  catch (x) { $("raised-body").replaceChildren(el("p", { className: "say", role: "alert" }, `Could not read the alerts: ${x.message}`), button("Try again", () => loadRaised())); }
  // Alerts come and go, but an open one stays as it is
  if ($("raised").open) alertsTimer = setTimeout(() => (openAlert ? 0 : loadRaised()), 20000);
}
function openRaised() {
  openAlert = null; $("raised-body").replaceChildren(el("p", {}, "Reading the alerts…")); $("raised").showModal(); loadRaised();
}
$("raised").addEventListener("close", () => { clearTimeout(alertsTimer); stopPlayer(); openAlert = null; });

const severe = (a) => el("span", { className: `severity s-${a.severity}` }, SEVERITY[a.severity] || a.severity);
function lasted(a) {
  const s = Math.max(0, Math.round(((a.ended ?? state.now) - a.started) / 1000));
  return s < 90 ? `${s} seconds` : s < 5400 ? `${Math.round(s / 60)} minutes` : `${(s / 3600).toFixed(1)} hours`;
}
function showRaised(message) {
  stopPlayer(); openAlert = null;
  const line = (a) => el("div", { className: "native" }, el("div", {}, el("strong", {}, a.text || a.label), el("div", { className: "sub" }, severe(a), ` ${a.pod}. ${a.started === null ? "" : `${when(a.started)}, ${a.resolved ? "lasted" : "for"} ${lasted(a)}`}${a.by ? `. Resolved by ${a.by}` : ""}${a.files.length ? `. ${a.files.map((f) => (f.graph ? "Graph" : `${f.count} pictures`)).join(", ")}` : ""}`)), el("div", { className: "row" }, button("Open", () => showOne(a)), ...(a.resolved ? [button(a.cleared ? "Put back" : "Clear", () => clearRaised([a], a.cleared))] : [])));
  const now = raised.filter((a) => !a.resolved), over = raised.filter((a) => a.resolved && !a.cleared), gone = raised.filter((a) => a.cleared);
  const box = (title, list, none) => el("fieldset", {}, el("legend", {}, title), ...(list.length ? list.map(line) : [el("p", {}, none)]));
  $("raised-body").replaceChildren(el("p", { className: "say", role: "status" }, message || ""),
    el("p", { className: "sub" }, "These come from the thresholds inside the NetBotz, which you set under Configure, Alerting. It forgets them about a day after they are over, and when it restarts."),
    box("Now", now, "Nothing is wrong."), box("Over", over, gone.length ? "None left." : "None in the last day."),
    ...(over.length ? [el("div", { className: "row" }, ...(over.length > 1 ? [button(`Clear all ${over.length}`, () => clearRaised(over, false))] : []), ...helpFor("alerts.clear", "Clear"))] : []),
    ...(gone.length ? [el("details", {}, el("summary", {}, `Cleared (${gone.length})`), ...gone.map(line))] : []));
}

async function clearRaised(list, back) {
  try { await post("api/netbotz-alerts/clear", { ids: list.map((a) => a.id), back }); await loadRaised(back ? "Put back." : list.length > 1 ? "Cleared." : "Cleared. You find it below until the NetBotz forgets it."); }
  catch (x) { await loadRaised(`Not changed: ${x.message}`); }
}
function showOne(a) {
  stopPlayer(); openAlert = a; clearTimeout(alertsTimer);
  const fact = (name, value) => (value ? [el("tr", {}, el("th", {}, name), el("td", {}, value))] : []);
  const say = el("p", { className: "say", role: "status" }), back = button("Back", () => { openAlert = null; loadRaised(); });
  const s = sensor(a.sensor_id), note = el("input", { type: "text", maxLength: 500 });
  const parts = [el("h3", {}, a.text || a.label), el("table", { className: "facts-table" }, el("tbody", {},
    ...fact("Severity", severe(a)), ...fact("Kind", a.kind), ...fact("Sensor", a.sensor), ...fact("Reading now", s ? show(s, s.value) : ""), ...fact("Pod", a.pod),
    ...fact("Started", a.started === null ? "" : when(a.started)), ...fact("Over since", a.ended === null ? "" : when(a.ended)), ...fact("Description", a.about), ...fact("Link or note", a.link), ...fact("Resolved by", a.by), ...fact("Comment", a.note)))];
  for (const f of a.files) parts.push(el("fieldset", {}, el("legend", {}, f.graph ? "Graph" : "Pictures"), el("p", { className: "sub" }, f.label), f.graph ? el("img", { className: "graph", alt: f.label, src: `alert-file/${f.id}/0` }) : sequence(f)));
  if (!a.resolved && state.config) {
    const mark = button("Mark as resolved", async () => {
      mark.disabled = back.disabled = true; tell(say, "Saving and checking. This can take ten seconds…");
      try { const r = await post("api/netbotz-alerts/resolve", { id: a.id, version: a.version, note: note.value }); openAlert = null; await loadRaised(r.outcome === "confirmed" ? "Marked as resolved." : sayOutcome(r)); }
      catch (x) { mark.disabled = back.disabled = false; tell(say, x.code ? `Not saved: ${x.message}` : "The dashboard did not answer, so we do not know whether it was saved."); }
    }, "primary");
    parts.push(el("fieldset", {}, el("legend", {}, "Resolve ", ...helpFor("alerts.resolve", "Resolve")), el("p", {}, "An alert usually ends by itself. If you end it while the problem lasts, the NetBotz reports it again only after the reading was fine in between."), field("Comment", note, "", "alerts.note"), el("div", { className: "row" }, mark)));
  }
  $("raised-body").replaceChildren(el("div", { className: "row" }, back), ...parts, say); $("raised").scrollTop = 0;
}

// Plays the pictures of an alert. They are loaded one after the other, because the
// NetBotz answers only one request at a time.
let loading = Promise.resolve(); // one after the other, also with several cameras
function stopPlayer() {
  for (const p of players) { p.on = false; clearInterval(p.timer); p.urls.forEach((u) => u && URL.revokeObjectURL(u)); }
  players = []; loading = Promise.resolve();
}
function sequence(f) {
  const me = { on: true, timer: 0, urls: [] }, img = el("img", { alt: "Picture of the alert" }), at = el("input", { type: "range", min: 0, max: f.count - 1, value: 0, ariaLabel: "Picture" }), words = el("span", { className: "sub" }), loaded = el("progress", { max: f.count, value: 0, ariaLabel: "Loaded" });
  const save = el("a", { download: "" }, "Save this picture");
  const draw = () => {
    const n = +at.value, url = me.urls[n];
    if (url) { img.src = url; save.href = url; save.download = `netbotz-alert-${n + 1}.jpg`; } save.hidden = !url;
    words.textContent = `${n + 1} of ${f.count}${f.times[n] ? `, ${when(f.times[n])}` : ""}${url ? "" : url === null ? ", missing" : ", loading…"}`;
  };
  const play = button("Play", () => {
    if (me.timer) { clearInterval(me.timer); me.timer = 0; play.textContent = "Play"; return; }
    if (+at.value >= f.count - 1) at.value = 0;
    const step = f.times[1] && f.times[f.count - 1] ? Math.min(1000, Math.max(50, (f.times[f.count - 1] - f.times[0]) / (f.count - 1))) : 200;
    play.textContent = "Stop";
    me.timer = setInterval(() => {
      const next = +at.value + 1;
      if (next >= f.count) { clearInterval(me.timer); me.timer = 0; play.textContent = "Play"; return; }
      if (me.urls[next] === undefined) return; // wait until it is there
      at.value = next; draw();
    }, step);
  });
  at.oninput = draw; players.push(me);
  loading = loading.then(async () => {
    for (let n = 0; n < f.count && me.on; n++) {
      let url = null;
      try { const r = await fetch(`alert-file/${f.id}/${n}`, { signal: AbortSignal.timeout(20000) }); if (r.ok) url = URL.createObjectURL(await r.blob()); } catch { /* shown as missing */ }
      if (!me.on) { if (url) URL.revokeObjectURL(url); return; }
      me.urls[n] = url; loaded.value = n + 1; if (n === +at.value) draw();
    }
    loaded.hidden = true;
  });
  draw();
  return el("div", { className: "sequence" }, img, at, el("div", { className: "row" }, play, words, loaded, save));
}
