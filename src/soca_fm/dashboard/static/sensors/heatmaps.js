"use strict";
// Heatmaps of the sensor map, chosen in the left column. The server lists them and sends each as a grid
// of colour steps or as coloured stretches of road (dashboard/heatmaps.py), so a new one appears here by
// itself. Event and road layers can be shown together, so each has its own colour (``ramp``). Of the kind
// "field", which colours the whole map, only one at a time: two on top of each other cannot be read.
// Uses map, el, theme and ago of sensors.js.
for (const [name, z] of [["heat-field", 340], ["heat-density", 341], ["heat-lines", 342],   // above tiles, below the veil and the markers
                         ["heat-top", 630]]) {   // a few single events: above the markers, below tooltips and popups
  map.createPane(name).style.zIndex = z;
  map.getPane(name).style.pointerEvents = "none";
}
const RAMPS = {   // low → high
  heat: { light: [[254, 217, 118], [253, 141, 60], [227, 26, 28], [128, 0, 38]],   // strong values stand out in both themes
          dark: [[150, 40, 90], [227, 60, 50], [253, 150, 50], [255, 240, 150]] },
  speed: { light: [[128, 0, 38], [227, 26, 28], [253, 141, 60], [240, 190, 60]],   // low = bad
           dark: [[255, 70, 70], [255, 130, 50], [255, 200, 80], [255, 245, 170]] },
  // one hue per layer that can be combined with others, checked for colour-blind readers
  violet: { light: [[216, 200, 250], [167, 120, 245], [124, 58, 237], [70, 20, 150]], dark: [[70, 40, 130], [155, 107, 240], [200, 170, 255], [240, 230, 255]] },
  gold: { light: [[250, 225, 130], [215, 165, 30], [176, 122, 0], [100, 65, 0]], dark: [[95, 70, 10], [184, 138, 16], [235, 190, 70], [255, 240, 190]] },
  teal: { light: [[170, 230, 220], [60, 180, 168], [0, 148, 136], [0, 75, 72]], dark: [[10, 75, 75], [26, 156, 156], [90, 210, 205], [215, 250, 245]] },
  magenta: { light: [[245, 190, 240], [220, 100, 212], [192, 38, 184], [110, 10, 105]], dark: [[110, 35, 110], [207, 79, 208], [240, 150, 240], [255, 225, 255]] },
  blue: { light: [[165, 200, 245], [95, 150, 235], [42, 111, 219], [15, 50, 130]], dark: [[30, 65, 130], [61, 134, 234], [130, 185, 255], [220, 238, 255]] },
  blue_low: { light: [[15, 50, 130], [42, 111, 219], [95, 150, 235], [165, 200, 245]], dark: [[220, 238, 255], [130, 185, 255], [61, 134, 234], [30, 65, 130]] },   // low = bad
  temperature: [[49, 54, 149], [116, 173, 209], [224, 243, 248], [254, 224, 144], [244, 109, 67], [165, 0, 38]],
  rain: [[255, 247, 200], [161, 218, 180], [65, 182, 196], [34, 94, 168], [50, 20, 110]],
};
const rampAt = (name, t) => {
  const r = RAMPS[name]?.[theme()] || RAMPS[name] || RAMPS.heat[theme()], x = t * (r.length - 1), i = Math.min(r.length - 2, Math.floor(x));
  return r[i].map((c, k) => Math.round(c + (r[i + 1][k] - c) * (x - i)));
};
const heatAlpha = (kind, t) => (kind === "density" ? Math.min(0.85, 0.15 + 1.4 * t) * Math.min(1, t / 0.12) : kind === "lines" ? 0.95 : 0.6);
const Heat = { list: [], on: new Map(), box: $("#heat"),   // on: id -> {grid, overlay, req, msg} of the heatmaps shown
               saved: JSON.parse(localStorage.getItem("soca-heatmap") || "{}") };   // {ids: [id], period: {id: period}}
const heatShown = () => Heat.list.filter((h) => Heat.on.has(h.id));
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
  const fade = () => (g.kind === "density" ? Math.max(0.45, Math.min(1, 1 - 0.2 * (map.getZoom() - 9))) : 1);   // close up one blob fills the map: let it show
  const o = L.imageOverlay(c.toDataURL(), g.bounds, { pane: `heat-${g.kind}`, attribution, opacity: fade() });
  o.resize = () => o.setOpacity(fade());
  return o;
}

const LINE_BINS = 16;   // one polyline object per colour: thousands of stretches stay quick to draw
const lineWeight = () => Math.max(2.5, Math.min(7, map.getZoom() - 6));
const lineCanvas = L.canvas({ pane: "heat-lines", padding: 0.3 });   // one for all: Leaflet keeps a canvas after its lines are gone
const topCanvas = L.canvas({ pane: "heat-top", padding: 0.3 });
function heatLines(g, attribution, under) {   // under: number of road layers drawn on top of this one; it shows as a wider band
  const bins = new Map();
  for (const [v, ...xy] of g.lines) {   // sent in drawing order, the worst last
    const b = Math.min(LINE_BINS - 1, Math.floor((v - 1) / 255 * LINE_BINS)), pts = [];
    for (let i = 0; i < xy.length; i += 2) pts.push([xy[i] / 1e5, xy[i + 1] / 1e5]);
    if (!bins.has(b)) bins.set(b, []);
    bins.get(b).push(pts);
  }
  const wide = g.bold || 0, where = wide ? { renderer: topCanvas, pane: "heat-top" } : { renderer: lineCanvas, pane: "heat-lines" };
  const style = (color, extra, opacity) => ({ ...where, interactive: false, extra, weight: lineWeight() + extra, opacity, color });
  const group = L.featureGroup([...bins].flatMap(([b, lines]) => [   // single events get an outline, so they do not look like sensors
    ...(wide ? [L.polyline(lines, style(theme() === "dark" ? "#000" : "#fff", wide + 8, 1)), L.polyline(lines, style(theme() === "dark" ? "#fff" : "#000", wide + 4, 1))] : []),
    L.polyline(lines, style(`rgb(${rampAt(g.ramp, b / (LINE_BINS - 1))})`, wide || 5 * under, wide ? 1 : heatAlpha("lines")))]));
  if (g.events) eventHits(g).forEach((h) => group.addLayer(h));
  group.resize = () => group.eachLayer((l) => l.setStyle({ weight: lineWeight() + l.options.extra }));
  group.getAttribution = () => attribution;
  return group;
}
// Single events (grid.events, in the order of grid.lines) can be clicked: an unseen wide line over each mark takes the click.
map.createPane("heat-hit").style.zIndex = 631;
map.getPane("heat-hit").style.pointerEvents = "none";   // only the lines themselves
const hitSvg = L.svg({ pane: "heat-hit", padding: 0.3 });
const clock = (iso) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
function eventCard(e) {
  const box = el("div", { class: "event-card" }), dl = el("dl");
  const row = (name, v) => { if (v) { const dd = el("dd"); dd.append(v); dl.append(el("dt", {}, name), dd); } };
  box.append(el("h4", {}, e.kind ? `${e.title}: ${e.kind}` : e.title));
  if (e.text || e.text_sl) box.append(el("p", {}, e.text || e.text_sl));
  row("Started", `${clock(e.start)} (${ago(e.start)})`);
  row("Status", e.open ? "still reported" : `no longer reported; last seen ${clock(e.last_report)}`);
  if (e.open && e.until) row("Expected end", clock(e.until));
  row("Road", e.road);
  row("Traffic", [e.effect, e.capacity && `${e.capacity} % of the road capacity left`].filter(Boolean).join(", "));
  row("Severity", e.severity);
  row("112 units nearby", (e.rescue || []).map((r) => `road accident in ${r.municipality}, ${clock(r.start)}`).join("; "));
  row("Reported by", e.reporter);
  const at = `${e.lat.toFixed(5)}, ${e.lon.toFixed(5)}`;
  row("Place", el("a", { href: `https://www.openstreetmap.org/?mlat=${e.lat}&mlon=${e.lon}#map=16/${e.lat}/${e.lon}`, target: "_blank", rel: "noopener" }, at));
  box.append(dl);
  if (e.text && e.text_sl) box.append(el("p", { class: "orig", lang: "sl" }, e.text_sl));
  return box;
}
function eventHits(g) {
  return g.events.map((e, i) => {
    const pts = []; for (let k = 1; k < g.lines[i].length; k += 2) pts.push([g.lines[i][k] / 1e5, g.lines[i][k + 1] / 1e5]);
    const hit = L.polyline(pts, { renderer: hitSvg, pane: "heat-hit", weight: lineWeight() + 18, opacity: 0, extra: 18 });
    hit.bindTooltip(`${e.title}, ${ago(e.start)}. Click for details.`, { sticky: true });
    hit.on("click", (ev) => {
      L.DomEvent.stopPropagation(ev); hit.closeTooltip();
      L.popup({ maxWidth: 320, className: "event-pop" }).setLatLng(ev.latlng).setContent(eventCard(e)).openOn(map);   // stays open when the layer is redrawn
    });
    return hit;
  });
}
map.on("zoomend", () => Heat.on.forEach((x) => x.overlay?.resize?.()));

function drawHeat() {
  for (const x of Heat.on.values()) if (x.overlay) { map.removeLayer(x.overlay); x.overlay = null; }
  const ready = heatShown().filter((m) => Heat.on.get(m.id).grid), roads = ready.filter((m) => { const g = Heat.on.get(m.id).grid; return g.lines && !g.bold; });
  for (const m of ready) {
    const x = Heat.on.get(m.id), g = x.grid, by = g.attribution || m.attribution;
    x.overlay = (g.lines ? heatLines(g, by, Math.max(0, roads.length - 1 - roads.indexOf(m))) : heatGrid(g, by)).addTo(map);
  }
}

function heatDetails(m) {   // periods, colour scale and notes of a heatmap that is shown, under its name
  const box = el("div", { class: "heat-details" });
  if (m.periods.length > 1) {
    const row = el("div", { class: "heat-periods", role: "group", "aria-label": "Period" });
    for (const p of m.periods) {
      const on = p.id === heatPeriod(m), btn = el("button", { type: "button", class: on ? "on" : "", "aria-pressed": on, "data-key": `${m.id}:${p.id}` }, p.label);
      btn.addEventListener("click", () => { Heat.saved.period = { ...Heat.saved.period, [m.id]: p.id }; loadHeat(m); });
      row.append(btn);
    }
    box.append(row);
  }
  const { grid: g, msg } = Heat.on.get(m.id);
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
  const note = g.note || m.note;
  if (note && Heat.on.size === 1) box.append(el("div", { class: "heat-note" }, note));
  else if (note) {                                             // several shown: keep the column short
    const more = el("details", { class: "heat-note" }); more.open = Heat.noteOpen === m.id;
    more.append(el("summary", { "data-key": `${m.id}:note` }, "About this map"), note);
    more.addEventListener("toggle", () => { if (more.open) Heat.noteOpen = m.id; else if (Heat.noteOpen === m.id) Heat.noteOpen = null; });
    box.append(more);
  }
  return box;
}

function drawHeatBox() {
  const list = $("#heat-list"), shown = heatShown(), key = list.contains(document.activeElement) && document.activeElement.dataset.key;
  list.textContent = "";
  $("#heat-now").textContent = !shown.length ? "off" : shown.length > 2 ? `${shown.length} shown` : shown.map((m) => m.label).join(" + ");
  for (const g of [...new Set(Heat.list.map((h) => h.group))]) {
    list.append(el("div", { class: "heat-group" }, g));
    for (const h of Heat.list.filter((x) => x.group === g)) {
      const lab = el("label", { class: "heat-row" }), box = el("input", { type: "checkbox", value: h.id, "data-key": h.id });
      box.checked = Heat.on.has(h.id);
      box.addEventListener("change", () => (box.checked ? showHeat(h) : hideHeat([h])));
      lab.append(box, el("span", {}, h.label)); list.append(lab);
      if (box.checked) list.append(heatDetails(h));
    }
  }
  if (shown.length) {
    const off = el("button", { type: "button", class: "heat-off", "data-key": "off" }, shown.length > 1 ? "Hide all heatmaps" : "Hide heatmap");
    off.addEventListener("click", () => { hideHeat(shown); $("#heat summary").focus(); });
    list.append(off);
  }
  if (key) list.querySelector(`[data-key="${key}"]`)?.focus();
}

function saveHeat() {
  Heat.saved = { ids: [...Heat.on.keys()], period: Heat.saved.period };
  localStorage.setItem("soca-heatmap", JSON.stringify(Heat.saved));
}

function dropHeat(ms) {
  for (const m of ms) { const x = Heat.on.get(m.id); if (x?.overlay) map.removeLayer(x.overlay); Heat.on.delete(m.id); }
}

function hideHeat(ms) { dropHeat(ms); saveHeat(); drawHeat(); drawHeatBox(); }

function showHeat(m) {
  if (m.kind === "field") dropHeat(heatShown().filter((h) => h.kind === "field"));
  Heat.on.set(m.id, { req: 0 });
  loadHeat(m);
}

async function loadHeat(m, quiet) {   // quiet: background refresh, keep the picture until the new one is here
  const x = Heat.on.get(m.id), my = ++x.req;
  saveHeat();
  if (!quiet) { x.grid = x.msg = null; drawHeat(); drawHeatBox(); }
  let g, err;
  try {
    g = await fetch(`/api/heatmaps/grid?${new URLSearchParams({ id: m.id, period: heatPeriod(m) })}`)
      .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
  } catch (e) { err = e; }
  if (my !== x.req || Heat.on.get(m.id) !== x) return;   // hidden, or another period was chosen meanwhile
  if (err) { if (!quiet) { x.msg = `Could not load the heatmap (${err.message}).`; drawHeatBox(); } return; }
  x.grid = g; drawHeat(); drawHeatBox();
}

Heat.box.open = localStorage.getItem("soca-heatmap-open") !== "0";
Heat.box.addEventListener("toggle", () => localStorage.setItem("soca-heatmap-open", Heat.box.open ? "1" : "0"));
fetch("/api/heatmaps").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((list) => {
  if (!list.length) return;
  Heat.list = list;
  const { ids, id } = Heat.saved;   // id: saved by the version that showed one at a time, "" = switched off
  const start = ids || (id == null ? [list[0].id] : [id]);
  Heat.box.hidden = false;
  drawHeatBox();
  list.filter((h) => start.includes(h.id)).forEach(showHeat);
  setInterval(() => heatShown().forEach((m) => loadHeat(m, true)), 10 * 60000);
}).catch(() => {});
