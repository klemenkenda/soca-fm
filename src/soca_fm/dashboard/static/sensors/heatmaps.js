"use strict";
// Heatmaps of the sensor map, chosen in the left column. The server lists them and sends each as a grid
// of colour steps or as coloured stretches of road (dashboard/heatmaps.py), so a new one appears here by
// itself. One at a time: two colour scales on top of each other cannot be read.
// Uses map, el, theme and ago of sensors.js.
map.createPane("heat").style.zIndex = 340;   // above tiles, below the veil and the markers
map.getPane("heat").style.pointerEvents = "none";
map.createPane("heat-top").style.zIndex = 630;   // a few single events: above the markers, below tooltips and popups
map.getPane("heat-top").style.pointerEvents = "none";
const RAMPS = {   // low → high
  heat: { light: [[254, 217, 118], [253, 141, 60], [227, 26, 28], [128, 0, 38]],   // strong values stand out in both themes
          dark: [[150, 40, 90], [227, 60, 50], [253, 150, 50], [255, 240, 150]] },
  speed: { light: [[128, 0, 38], [227, 26, 28], [253, 141, 60], [240, 190, 60]],   // low = bad
           dark: [[255, 70, 70], [255, 130, 50], [255, 200, 80], [255, 245, 170]] },
  temperature: [[49, 54, 149], [116, 173, 209], [224, 243, 248], [254, 224, 144], [244, 109, 67], [165, 0, 38]],
  rain: [[255, 247, 200], [161, 218, 180], [65, 182, 196], [34, 94, 168], [50, 20, 110]],
};
const rampAt = (name, t) => {
  const r = RAMPS[name]?.[theme()] || RAMPS[name] || RAMPS.heat[theme()], x = t * (r.length - 1), i = Math.min(r.length - 2, Math.floor(x));
  return r[i].map((c, k) => Math.round(c + (r[i + 1][k] - c) * (x - i)));
};
const heatAlpha = (kind, t) => (kind === "density" ? Math.min(0.85, 0.15 + 1.4 * t) * Math.min(1, t / 0.12) : kind === "lines" ? 0.95 : 0.6);
const Heat = { list: [], grid: null, overlay: null, req: 0, box: $("#heat"),
               saved: JSON.parse(localStorage.getItem("soca-heatmap") || "{}") };   // {id, period: {id: period}}
const heatMeta = () => Heat.list.find((h) => h.id === Heat.saved.id);
const heatPeriod = (m) => (m.periods.find((p) => p.id === Heat.saved.period?.[m.id]) ? Heat.saved.period[m.id] : m.default);

function heatGrid(g, attribution) {
  const c = document.createElement("canvas"); c.width = g.nx; c.height = g.ny;
  const ctx = c.getContext("2d"), img = ctx.createImageData(g.nx, g.ny), b = atob(g.values);
  const lut = [...Array(256)].map((_, v) => (v ? [...rampAt(g.ramp, (v - 1) / 254), Math.round(255 * heatAlpha(g.kind, (v - 1) / 254))] : null));
  for (let i = 0; i < b.length; i++) {
    const v = b.charCodeAt(i);
    if (v) img.data.set(lut[v], i * 4);   // 0 = nothing here
  }
  ctx.putImageData(img, 0, 0);
  return L.imageOverlay(c.toDataURL(), g.bounds, { pane: "heat", attribution });
}

const LINE_BINS = 16;   // one polyline object per colour: thousands of stretches stay quick to draw
const lineWeight = () => Math.max(2.5, Math.min(7, map.getZoom() - 6));
const lineCanvas = L.canvas({ pane: "heat", padding: 0.3 });   // one for all: Leaflet keeps a canvas after its lines are gone
const topCanvas = L.canvas({ pane: "heat-top", padding: 0.3 });
function heatLines(g, attribution) {
  const bins = new Map();
  for (const [v, ...xy] of g.lines) {   // sent in drawing order, the worst last
    const b = Math.min(LINE_BINS - 1, Math.floor((v - 1) / 255 * LINE_BINS)), pts = [];
    for (let i = 0; i < xy.length; i += 2) pts.push([xy[i] / 1e5, xy[i + 1] / 1e5]);
    if (!bins.has(b)) bins.set(b, []);
    bins.get(b).push(pts);
  }
  const wide = g.bold || 0, where = wide ? { renderer: topCanvas, pane: "heat-top" } : { renderer: lineCanvas, pane: "heat" };
  const style = (color, extra, opacity) => ({ ...where, interactive: false, extra, weight: lineWeight() + extra, opacity, color });
  const group = L.featureGroup([...bins].flatMap(([b, lines]) => [   // single events get an outline, so they do not look like sensors
    ...(wide ? [L.polyline(lines, style(theme() === "dark" ? "#000" : "#fff", wide + 8, 1)), L.polyline(lines, style(theme() === "dark" ? "#fff" : "#000", wide + 4, 1))] : []),
    L.polyline(lines, style(`rgb(${rampAt(g.ramp, b / (LINE_BINS - 1))})`, wide, wide ? 1 : heatAlpha("lines")))]));
  group.resize = () => group.eachLayer((l) => l.setStyle({ weight: lineWeight() + l.options.extra }));
  group.getAttribution = () => attribution;
  return group;
}
map.on("zoomend", () => Heat.overlay?.resize?.());

function drawHeat() {
  if (Heat.overlay) { map.removeLayer(Heat.overlay); Heat.overlay = null; }
  const g = Heat.grid, m = heatMeta();
  if (g && m) Heat.overlay = (g.lines ? heatLines : heatGrid)(g, g.attribution || m.attribution).addTo(map);
}

function heatDetails(m, msg) {   // periods, colour scale and notes of the chosen heatmap, under its name
  const box = el("div", { class: "heat-details" });
  if (m.periods.length > 1) {
    const row = el("div", { class: "heat-periods", role: "group", "aria-label": "Period" });
    for (const p of m.periods) {
      const on = p.id === heatPeriod(m), btn = el("button", { type: "button", class: on ? "on" : "", "aria-pressed": on }, p.label);
      btn.addEventListener("click", () => { Heat.saved.period = { ...Heat.saved.period, [m.id]: p.id }; loadHeat(); });
      row.append(btn);
    }
    box.append(row);
  }
  const g = Heat.grid;
  if (!g) { box.append(el("div", { class: "heat-text" }, msg || "Loading…")); return box; }
  box.append(el("div", { class: "heat-text" }, g.summary));
  if (g.max > g.min) {
    const bar = el("div", { class: "heat-bar" });
    bar.style.background = `linear-gradient(90deg, ${[0, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1].map((t) =>
      `rgba(${rampAt(g.ramp, t)},${g.kind === "density" && !t ? 0 : Math.max(heatAlpha(g.kind, t), g.kind === "field" ? 0.8 : 0)}) ${t * 100}%`)})`;
    const at = (t) => g.min + (g.max - g.min) * (g.scale === "sqrt" ? t * t : t);
    const lab = el("div", { class: "heat-ticks" });
    [0, .5, 1].forEach((t) => lab.append(el("span", {}, (g.over && t === 1 ? "≥ " : "") + at(t).toLocaleString("en-US", { maximumSignificantDigits: 2 }))));
    box.append(bar, lab, el("div", { class: "heat-unit" }, g.unit));
  }
  if (g.updated) box.append(el("div", { class: "heat-unit" }, "Updated " + ago(new Date(g.updated * 1000).toISOString())));
  if (g.note || m.note) box.append(el("div", { class: "heat-note" }, g.note || m.note));
  return box;
}

function drawHeatBox(msg) {
  const m = heatMeta(), list = $("#heat-list"); list.textContent = "";
  $("#heat-now").textContent = m ? m.label : "off";
  const row = (id, label) => {
    const lab = el("label", { class: "heat-row" }), r = el("input", { type: "radio", name: "heatmap", value: id });
    r.checked = id === (m ? m.id : "");
    r.addEventListener("change", () => { Heat.saved.id = id; loadHeat(); $(`#heat-list input[value="${id}"]`)?.focus(); });
    lab.append(r, el("span", {}, label)); list.append(lab);
  };
  row("", "Off");
  for (const g of [...new Set(Heat.list.map((h) => h.group))]) {
    list.append(el("div", { class: "heat-group" }, g));
    for (const h of Heat.list.filter((x) => x.group === g)) {
      row(h.id, h.label);
      if (h === m) list.append(heatDetails(m, msg));
    }
  }
}

async function loadHeat(quiet) {   // quiet: background refresh, keep the picture until the new one is here
  localStorage.setItem("soca-heatmap", JSON.stringify(Heat.saved));
  const m = heatMeta(), my = ++Heat.req;
  if (!quiet || !m) { Heat.grid = null; drawHeat(); drawHeatBox(); }
  if (!m) return;
  let g, err;
  try {
    g = await fetch(`/api/heatmaps/grid?${new URLSearchParams({ id: m.id, period: heatPeriod(m) })}`)
      .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
  } catch (e) { err = e; }
  if (my !== Heat.req) return;   // another heatmap or period was chosen meanwhile
  if (err) { if (!quiet) drawHeatBox(`Could not load the heatmap (${err.message}).`); return; }
  Heat.grid = g; drawHeat();
  const focus = document.activeElement?.closest?.("#heat-list") && document.activeElement;
  drawHeatBox();
  if (focus) (focus.value ? $(`#heat-list input[value="${focus.value}"]`) : $("#heat-list .heat-periods .on"))?.focus();
}

Heat.box.open = localStorage.getItem("soca-heatmap-open") !== "0";
Heat.box.addEventListener("toggle", () => localStorage.setItem("soca-heatmap-open", Heat.box.open ? "1" : "0"));
fetch("/api/heatmaps").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((list) => {
  if (!list.length) return;
  Heat.list = list;
  if (Heat.saved.id == null) Heat.saved.id = list[0].id;   // first visit; "" = switched off by the user
  Heat.box.hidden = false;
  loadHeat();
  setInterval(() => loadHeat(true), 10 * 60000);
}).catch(() => {});
