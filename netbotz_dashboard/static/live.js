"use strict";
// ---- Live view ----
// Reads pictures that arrive one after the other, each with its length in front.
let live = null; // { camera, stop, picture, zoom, at, best, times }

function openLive(camera) {
  $("live-title").textContent = `Live view: ${camera.label}`;
  const sizes = camera.resolutions, use = sizes.includes("640x480") ? "640x480" : sizes[0];
  $("live-size").replaceChildren(...sizes.map((r) => el("option", { value: r, selected: r === use }, r)));
  $("live-zoom").value = "1"; $("live-full").hidden = !document.fullscreenEnabled;
  live = { camera, stop: null, picture: null, zoom: 1, at: { x: 0.5, y: 0.5 }, best: 0, smooth: 0, times: [] };
  $("live").showModal(); startLive();
}
function stopLive() { if (live?.stop) live.stop.abort(); live?.picture?.close?.(); live = null; }
$("live").addEventListener("close", () => { if (document.fullscreenElement) document.exitFullscreen(); stopLive(); });

async function startLive() {
  const me = live, stop = new AbortController(), sorry = $("live-error");
  me.stop?.abort(); me.stop = stop; me.times = []; me.best = me.smooth = 0;
  sorry.hidden = false; sorry.textContent = "Connecting…"; $("live-again").hidden = true; $("live-rate").textContent = "";
  let problem = "", paused = false;
  try {
    const r = await fetch(`live/${me.camera.id}.jpg?res=${$("live-size").value}`, { signal: stop.signal });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `HTTP ${r.status}`);
    const reader = r.body.getReader();
    let buffer = new Uint8Array(0);
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const joined = new Uint8Array(buffer.length + value.length); joined.set(buffer); joined.set(value, buffer.length); buffer = joined;
      let newest = null;
      while (buffer.length >= 4) {
        const size = new DataView(buffer.buffer, buffer.byteOffset).getUint32(0);
        if (!size) { paused = true; break; } // the time is up
        if (buffer.length < 4 + size) break;
        newest = buffer.slice(4, 4 + size); buffer = buffer.slice(4 + size);
      }
      if (!newest) continue; // only the newest one counts, if several came at once
      const picture = await createImageBitmap(new Blob([newest], { type: "image/jpeg" })).catch(() => null);
      if (stop.signal.aborted || live !== me) { picture?.close(); return; }
      if (!picture) continue;
      me.picture?.close(); me.picture = picture; sorry.hidden = true; drawLive(true);
      const now = performance.now(); me.times.push(now); while (now - me.times[0] > 3000) me.times.shift();
      $("live-rate").textContent = me.times.length > 2 ? `${((me.times.length - 1) * 1000 / (now - me.times[0])).toFixed(1)} pictures a second` : "";
    }
  } catch (x) { problem = x.message; }
  if (stop.signal.aborted || live !== me) return;
  sorry.hidden = false; sorry.textContent = paused ? "Paused after 10 minutes, to spare the NetBotz." : `No live view: ${problem || "the camera stopped sending pictures"}. Press Continue to try again.`;
  $("live-rate").textContent = ""; $("live-again").hidden = false;
}

// Turned and mirrored like the widget, with the chosen part enlarged.
function drawLive(measure) {
  const { picture, zoom, at, camera } = live, canvas = $("live-canvas"), pen = canvas.getContext("2d", { willReadFrequently: true });
  const { rotate, flip } = camera.rotate ? camera : shown.camera, side = rotate === "90" || rotate === "270";
  const width = side ? picture.height : picture.width, height = side ? picture.width : picture.height;
  if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
  const keep = (v) => Math.max(0.5 / zoom, Math.min(1 - 0.5 / zoom, v)); at.x = keep(at.x); at.y = keep(at.y);
  pen.save(); pen.imageSmoothingEnabled = zoom < 4;
  pen.translate(width / 2, height / 2); pen.scale(zoom, zoom); pen.translate(width * (0.5 - at.x), height * (0.5 - at.y));
  pen.scale(flip === "horizontal" ? -1 : 1, flip === "vertical" ? -1 : 1); pen.rotate(rotate * Math.PI / 180);
  pen.drawImage(picture, -picture.width / 2, -picture.height / 2); pen.restore();
  if (measure) measureLive(picture, rotate, flip);
}

// Sharp pictures have strong differences between neighboring dots. This adds them up in
// the middle of the visible part, where the date of the camera is not in the way.
const probe = document.createElement("canvas");
function measureLive(picture, rotate, flip) {
  const { zoom, at } = live, size = Math.round(Math.min(256, picture.height / 2)), pen = probe.getContext("2d", { willReadFrequently: true });
  // From the place on the screen back to the place in the camera's own picture
  let x = (at.x - 0.5) * (flip === "horizontal" ? -1 : 1), y = (at.y - 0.5) * (flip === "vertical" ? -1 : 1);
  if (rotate === "90") [x, y] = [y, -x]; else if (rotate === "180") [x, y] = [-x, -y]; else if (rotate === "270") [x, y] = [-y, x];
  const part = zoom === 1 ? Math.round(picture.height / 2) : Math.round(picture.height / zoom), use = Math.min(part, size);
  probe.width = probe.height = use;
  const cx = Math.max(use / 2, Math.min(picture.width - use / 2, (x + 0.5) * picture.width)), cy = Math.max(use / 2, Math.min(picture.height - use / 2, (y + 0.5) * picture.height));
  pen.drawImage(picture, Math.round(cx - use / 2), Math.round(cy - use / 2), use, use, 0, 0, use, use);
  const d = pen.getImageData(0, 0, use, use).data, grey = new Float32Array(use * use);
  for (let i = 0; i < grey.length; i++) grey[i] = 0.3 * d[i * 4] + 0.59 * d[i * 4 + 1] + 0.11 * d[i * 4 + 2];
  let sum = 0, squares = 0, n = 0;
  for (let r = 1; r < use - 1; r++) for (let c = 1; c < use - 1; c++) { const i = r * use + c, v = 4 * grey[i] - grey[i - 1] - grey[i + 1] - grey[i - use] - grey[i + use]; sum += v; squares += v * v; n++; }
  const sharp = Math.sqrt(Math.max(0, squares / n - (sum / n) ** 2));
  live.smooth = live.smooth ? live.smooth * 0.6 + sharp * 0.4 : sharp;
  if (live.best && live.smooth > live.best * 1.01) live.rising = performance.now();
  live.best = Math.max(live.best, live.smooth);
  const now = live.best ? live.smooth / live.best : 0;
  document.querySelector("#live .meter i").style.width = `${now * 100}%`; document.querySelector("#live .meter b").style.left = "calc(100% - 3px)";
  $("live-sharp").textContent = live.best < 1.5 ? "Too dark or too plain" : performance.now() - (live.rising || -1e9) < 800 ? "Getting sharper" : `${Math.round(now * 100)} % of the best`;
}

const again = () => { if (live) { live.best = live.smooth = 0; } };
$("live-size").onchange = () => live && startLive();
$("live-zoom").onchange = () => { if (!live) return; live.zoom = +$("live-zoom").value; again(); $("live-canvas").classList.toggle("zoomed", live.zoom > 1); if (live.picture) drawLive(false); };
$("live-reset").onclick = again; $("live-again").onclick = () => live && startLive();
$("live-full").onclick = () => (document.fullscreenElement ? document.exitFullscreen() : $("live-picture").requestFullscreen());
{ // Drag to look at another part
  const canvas = $("live-canvas"); let from = null;
  canvas.onpointerdown = (e) => { if (!live || live.zoom === 1) return; canvas.setPointerCapture(e.pointerId); from = { x: e.clientX, y: e.clientY, at: { ...live.at } }; };
  canvas.onpointermove = (e) => { if (!from || !live?.picture) return; const r = canvas.getBoundingClientRect(), scale = Math.min(r.width / canvas.width, r.height / canvas.height) * live.zoom; live.at = { x: from.at.x - (e.clientX - from.x) / scale / canvas.width, y: from.at.y - (e.clientY - from.y) / scale / canvas.height }; drawLive(false); };
  canvas.onpointerup = canvas.onpointercancel = () => { if (from) { from = null; again(); } };
}
