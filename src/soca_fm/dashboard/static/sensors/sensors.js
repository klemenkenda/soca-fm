"use strict";
// SOČA·FM sensor explorer: tree filter → map → site drawer (latest readings + chart).
// asked for first: map tiles take all the browser's connections to this host, warnings must not queue behind them
let firstWarnings = fetch("/api/sensors/warnings");
firstWarnings.catch(() => {});   // reported by loadWarnings
const $ = (s) => document.querySelector(s);
const el = (tag, attrs = {}, text) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
};
const PALETTES = {
  dark: ["#8b5cf6", "#22d3ee", "#34d399", "#fbbf24", "#f472b6", "#60a5fa", "#a3e635", "#fb7185", "#c084fc", "#2dd4bf", "#f97316", "#94a3b8"],
  light: ["#7c3aed", "#0891b2", "#059669", "#d97706", "#db2777", "#2563eb", "#65a30d", "#e11d48", "#9333ea", "#0d9488", "#ea580c", "#64748b"],
};
const CAT_ORDER = ["In-situ sensors", "Published datasets", "Satellite", "Models & reanalysis", "National & statistics"];
const theme = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
const fmtInt = (n) => (n == null ? "—" : Math.round(n).toLocaleString("en-US"));
function fmtVal(v) {
  if (v == null || Number.isNaN(v)) return "—";
  const a = Math.abs(v);
  if (a !== 0 && (a < 0.001 || a >= 1e6)) return v.toExponential(2);
  return v.toLocaleString("en-US", { maximumSignificantDigits: 4 });
}
function ago(iso) {
  if (!iso) return "—";
  const m = (Date.now() - new Date(iso).getTime()) / 60000;
  if (m < 1) return "just now";
  if (m < 60) return Math.round(m) + " min ago";
  if (m < 48 * 60) return Math.round(m / 60) + " h ago";
  if (m < 60 * 24 * 400) return Math.round(m / 1440) + " d ago";
  return new Date(iso).toISOString().slice(0, 10);
}

const S = { sites: [], byId: {}, checked: new Set(), open: new Set(["In-situ sensors"]), search: "",
            domainColor: {}, site: null, seriesId: null, range: 365, markers: {}, flags: {}, warn: { sites: {} }, chart: null };
const DOMAIN_LABEL = { aq: "air quality" };   // display names; keys stay (saved filters use them)
const domainLabel = (d) => DOMAIN_LABEL[d] || String(d).replace(/_/g, " ");
const leafKey = (s, [src, g]) => [s.category, s.domain, src, g].join("|");

// ------------------------------------------------------------------ map
// opens on the whole country; one zoom level further out is allowed; panning stays near the country
let SI_BOUNDS = L.latLngBounds([45.42, 13.37], [46.88, 16.61]);
const map = L.map("map", { preferCanvas: true, zoomControl: true, attributionControl: true, zoomSnap: 0.25,
                           maxBounds: SI_BOUNDS.pad(0.7), maxBoundsViscosity: 0.9 });
// country fit = the whole country fits, by width or by height, whichever is limiting;
// recomputed whenever the map area changes size (window, side panel opening/closing)
let fitZoom = null;   // zoom of the last whole-country fit; while the user stays there, keep refitting
function fitZoomLimit() {
  map.options.minZoom = 0;   // getBoundsZoom never returns less than the current minZoom
  const z = map.getBoundsZoom(SI_BOUNDS, false, L.point(12, 12));
  const atFit = fitZoom == null || map.getZoom() <= fitZoom + 0.01;
  map.setMinZoom(z - 1);   // one level beyond the whole-country view
  if (atFit || map.getZoom() < z) { map.setView(SI_BOUNDS.getCenter(), z, { animate: false }); fitZoom = z; }
}
fitZoomLimit();
let fzT;
new ResizeObserver(() => { clearTimeout(fzT); fzT = setTimeout(() => { map.invalidateSize(); fitZoomLimit(); }, 80); }).observe($("#map"));

// everything outside Slovenia under a veil, so the country stands out
map.createPane("mask").style.zIndex = 350;   // above tiles, below markers
let mask, outline;
// veil outside Slovenia: starts ~10 km beyond the border (rounded) and fades to white further out;
// stacked bands, each adding a little opacity (1 - (1 - a)^n after n bands)
const ringsOf = (g) => (g.type === "Polygon" ? [g.coordinates] : g.coordinates).map((p) => p[0].map(([x, y]) => [y, x]));
function drawMask() {
  if (!outline) return;
  if (mask) map.removeLayer(mask);
  const light = theme() === "light";
  const svg = L.svg({ pane: "mask" });
  const world = [[-89, -179], [-89, 179], [89, 179], [89, -179]];
  const n = outline.bands.length, target = light ? 0.9 : 0.8;
  const a = 1 - Math.pow(1 - target, 1 / n);
  mask = L.layerGroup(outline.bands.map((b) => L.polygon([world, ...ringsOf(b.geometry)], {
    renderer: svg, pane: "mask", interactive: false, stroke: false,
    fillColor: light ? "#ffffff" : "#03040a", fillOpacity: a,
  })));
  mask.addTo(map);
}
fetch("/api/sensors/outline").then((r) => r.json()).then((g) => {
  outline = g; drawMask();
  SI_BOUNDS = L.geoJSON(g.border).getBounds();   // exact extent
  map.setMaxBounds(SI_BOUNDS.pad(0.7)); fitZoomLimit();
}).catch(() => {});
// background maps (no API keys)
const ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/";
const ESRI_ATTR = 'Tiles &copy; <a href="https://www.esri.com">Esri</a>';
const BASEMAPS = {
  // GURS tiles come through our cache; Esri terrain underneath fills tiles GURS has not delivered yet
  gurs: { label: "GURS", layers: () => [[ESRI + "World_Topo_Map/MapServer/tile/{z}/{y}/{x}", 19], ["/tiles/gurs-topo/{z}/{x}/{y}.jpg", 17]], cls: "tiles-gurs",
    attr: '&copy; <a href="https://www.e-prostor.gov.si/">Geodetska uprava RS</a> (DPK, DTK 50), CC BY 4.0' },
  terrain: { label: "Terrain", cls: "tiles-terrain", layers: () => [[ESRI + "World_Topo_Map/MapServer/tile/{z}/{y}/{x}", 19]],
    attr: ESRI_ATTR + " &mdash; Esri, HERE, Garmin, USGS, &copy; OpenStreetMap contributors" },
  satellite: { label: "Satellite", layers: () => [[ESRI + "World_Imagery/MapServer/tile/{z}/{y}/{x}", 19]],
    attr: ESRI_ATTR + " &mdash; Esri, Maxar, Earthstar Geographics" },
  osm: { label: "OpenStreetMap", cls: "tiles-darken", layers: () => [["https://tile.openstreetmap.org/{z}/{x}/{y}.png", 19]],
    attr: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' },
};
let tiles = [];
let basemap = BASEMAPS[localStorage.getItem("soca-basemap")] ? localStorage.getItem("soca-basemap") : "gurs";
function setTiles() {
  tiles.forEach((l) => map.removeLayer(l));
  const b = BASEMAPS[basemap];
  tiles = b.layers().map(([url, maxNative], i) => L.tileLayer(url, { maxZoom: 19, maxNativeZoom: maxNative,
                                                                  attribution: i === 0 ? b.attr : "" }).addTo(map));
  for (const c of ["tiles-darken", "tiles-terrain", "tiles-gurs"]) document.documentElement.classList.toggle(c, b.cls === c);
}
setTiles();
const BaseCtl = L.Control.extend({
  options: { position: "topright" },
  onAdd() {
    const box = L.DomUtil.create("div", "leaflet-bar basemap-ctl");
    for (const [k, b] of Object.entries(BASEMAPS)) {
      const a = L.DomUtil.create("button", k === basemap ? "on" : "", box);
      a.type = "button"; a.textContent = b.label; a.title = `Background: ${b.label}`;
      L.DomEvent.on(a, "click", (ev) => {
        L.DomEvent.stop(ev); basemap = k; localStorage.setItem("soca-basemap", k); setTiles();
        box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === a));
      });
    }
    L.DomEvent.disableClickPropagation(box);
    return box;
  },
});
new BaseCtl().addTo(map);

// ------------------------------------------------------------------ heatmaps
// The server lists them and sends each as a grid of colour steps (dashboard/heatmaps.py), so a new one
// appears here by itself. One at a time: two colour scales on top of each other cannot be read.
map.createPane("heat").style.zIndex = 340;   // above tiles, below the veil and the markers
map.getPane("heat").style.pointerEvents = "none";
const HEAT_RAMP = {   // low → high; strong values stand out from the background in both themes
  light: [[254, 217, 118], [253, 141, 60], [227, 26, 28], [128, 0, 38]],
  dark: [[150, 40, 90], [227, 60, 50], [253, 150, 50], [255, 240, 150]],
};
const rampAt = (t) => {
  const r = HEAT_RAMP[theme()], x = t * (r.length - 1), i = Math.min(r.length - 2, Math.floor(x));
  return r[i].map((c, k) => Math.round(c + (r[i + 1][k] - c) * (x - i)));
};
const heatAlpha = (kind, t) => (kind === "density" ? Math.min(0.85, 0.15 + 1.4 * t) * Math.min(1, t / 0.12) : 0.6);
const Heat = { list: [], grid: null, overlay: null, req: 0, box: null,
               saved: JSON.parse(localStorage.getItem("soca-heatmap") || "{}") };   // {id, period: {id: period}}
const heatMeta = () => Heat.list.find((h) => h.id === Heat.saved.id);
const heatPeriod = (m) => (m.periods.find((p) => p.id === Heat.saved.period?.[m.id]) ? Heat.saved.period[m.id] : m.default);

function drawHeat() {
  if (Heat.overlay) { map.removeLayer(Heat.overlay); Heat.overlay = null; }
  const g = Heat.grid, m = heatMeta();
  if (!g || !m) return;
  const c = document.createElement("canvas"); c.width = g.nx; c.height = g.ny;
  const ctx = c.getContext("2d"), img = ctx.createImageData(g.nx, g.ny), b = atob(g.values);
  for (let i = 0; i < b.length; i++) {
    const v = b.charCodeAt(i); if (!v) continue;   // 0 = nothing here
    const t = (v - 1) / 254;
    img.data.set([...rampAt(t), Math.round(255 * heatAlpha(g.kind, t))], i * 4);
  }
  ctx.putImageData(img, 0, 0);
  Heat.overlay = L.imageOverlay(c.toDataURL(), g.bounds, { pane: "heat", attribution: m.attribution }).addTo(map);
}

function drawHeatBox(msg) {
  const box = Heat.box, m = heatMeta(); if (!box) return;
  box.textContent = "";
  const top = el("label", { class: "heat-top" }, "Heatmap"), sel = el("select");
  sel.append(el("option", { value: "" }, "Off"));
  const groups = [...new Set(Heat.list.map((h) => h.group))];
  for (const g of groups) {   // headings only once there is something to tell apart
    const to = groups.length > 1 ? sel.appendChild(el("optgroup", { label: g })) : sel;
    Heat.list.filter((h) => h.group === g).forEach((h) => to.append(el("option", { value: h.id }, h.label)));
  }
  sel.value = m ? m.id : "";
  sel.addEventListener("change", () => { Heat.saved.id = sel.value; loadHeat(); });
  top.append(sel); box.append(top);
  if (!m) return;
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
  if (!g) { box.append(el("div", { class: "heat-text" }, msg || "Loading…")); return; }
  box.append(el("div", { class: "heat-text" }, g.summary));
  if (g.max > g.min) {
    const bar = el("div", { class: "heat-bar" });
    bar.style.background = `linear-gradient(90deg, ${[0, .1, .25, .5, .75, 1].map((t) =>
      `rgba(${rampAt(t)},${g.kind === "density" && !t ? 0 : heatAlpha(g.kind, t)}) ${t * 100}%`)})`;
    const at = (t) => g.min + (g.max - g.min) * (g.scale === "sqrt" ? t * t : t);
    const lab = el("div", { class: "heat-ticks" });
    [0, .5, 1].forEach((t) => lab.append(el("span", {}, at(t).toLocaleString("en-US", { maximumSignificantDigits: 2 }))));
    box.append(bar, lab, el("div", { class: "heat-unit" }, g.unit));
  }
  if (g.updated) box.append(el("div", { class: "heat-unit" }, "Updated " + ago(new Date(g.updated * 1000).toISOString())));
  if (m.note) box.append(el("div", { class: "heat-note" }, m.note));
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
  Heat.grid = g; drawHeat(); drawHeatBox();
}

const HeatCtl = L.Control.extend({
  options: { position: "topright" },
  onAdd() {
    Heat.box = L.DomUtil.create("div", "leaflet-bar heat-ctl");
    L.DomEvent.disableClickPropagation(Heat.box); L.DomEvent.disableScrollPropagation(Heat.box);
    return Heat.box;
  },
});
fetch("/api/heatmaps").then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }).then((list) => {
  if (!list.length) return;
  Heat.list = list;
  if (Heat.saved.id == null) Heat.saved.id = list[0].id;   // first visit; "" = switched off by the user
  new HeatCtl().addTo(map);
  loadHeat();
  setInterval(() => loadHeat(true), 10 * 60000);
}).catch(() => {});

const layer = L.layerGroup().addTo(map);
const renderer = L.canvas({ padding: 0.3 });

function markerStyle(s, selected) {
  const c = S.domainColor[s.domain] || "#94a3b8";
  const model = s.category === "Models & reanalysis", sat = s.category === "Satellite";
  if (s.approx && !selected) return { renderer, radius: 5, color: c, weight: 1.5, dashArray: "2 2", fillColor: c, fillOpacity: 0.2, opacity: 0.9 };
  return { renderer, radius: selected ? 9 : sat ? 7 : model ? 5 : 4.5, color: selected ? (theme() === "light" ? "#0f172a" : "#fff") : c,
           weight: selected ? 3 : model || sat ? 2 : 1, fillColor: c, fillOpacity: model || sat ? 0.15 : 0.85, opacity: 0.95 };
}

// live = a reading in the last 48 h (forecasts reaching into the future are not "live")
const isLive = (s) => s.last != null && Date.now() / 1000 - s.last < 48 * 3600 && s.last < Date.now() / 1000 + 3 * 3600;
S.liveOnly = localStorage.getItem("soca-sensor-live") === "1";
function visible(s) {
  if (S.liveOnly && !isLive(s)) return false;
  if (S.search && !(`${s.name} ${s.source} ${s.id}`.toLowerCase().includes(S.search))) return false;
  return s.leaves.some((l) => S.checked.has(leafKey(s, l)));
}

// sites at exactly the same place are spread on a ring around it, with legs to the true point
function stackOffsets(n) {
  if (n <= 12) {   // one ring
    const r = Math.max(16, 6 + n * 3.2);
    return [...Array(n)].map((_, i) => { const a = -Math.PI / 2 + i * 2 * Math.PI / n; return [r * Math.cos(a), r * Math.sin(a)]; });
  }
  return [...Array(n)].map((_, i) => {   // many: spiral
    const a = i * 0.9 + 0.5, r = 14 + 4.2 * a;
    return [r * Math.cos(a), r * Math.sin(a)];
  });
}
function layoutStacks() {
  for (const st of S.stacks || []) {
    const c = map.latLngToLayerPoint(st.center);
    stackOffsets(st.ids.length).forEach(([dx, dy], i) => {
      const ll = map.layerPointToLatLng(L.point(c.x + dx, c.y + dy));
      S.markers[st.ids[i]]?.setLatLng(ll);
      S.flags[st.ids[i]]?.setLatLng(ll);
      st.legs[i].setLatLngs([st.center, ll]);
    });
  }
}
map.on("zoomend", layoutStacks);

function drawMap() {
  layer.clearLayers();
  S.markers = {};
  S.flags = {};
  S.stacks = [];
  let onMap = 0;
  const nomap = [];
  const shown = [], at = new Map();
  for (const s of S.sites) {
    if (!visible(s)) continue;
    if (s.lat == null || s.lon == null) { nomap.push(s); continue; }
    shown.push(s);
    const k = s.lat.toFixed(5) + "," + s.lon.toFixed(5);
    at.set(k, (at.get(k) || []).concat(s.id));
  }
  const legColor = theme() === "light" ? "#475569" : "#cbd5e1";
  for (const ids of at.values()) {   // legs and centre dots first, so markers draw on top
    if (ids.length < 2) continue;
    const s0 = S.byId[ids[0]], center = L.latLng(s0.lat, s0.lon);
    const legs = ids.map(() => L.polyline([center, center], { renderer, weight: 1, color: legColor, opacity: 0.55, interactive: false }).addTo(layer));
    L.circleMarker(center, { renderer, radius: 2.5, weight: 0, fillColor: legColor, fillOpacity: 0.9, interactive: false }).addTo(layer);
    S.stacks.push({ center, ids, legs });
  }
  for (const s of shown) {
    const m = L.circleMarker([s.lat, s.lon], markerStyle(s, S.site?.id === s.id));
    m.bindTooltip(`<b>${esc(s.name)}</b><br><span style="opacity:.7">${esc(s.sources.join(" + "))} · ${s.n} series${s.approx ? " · approximate position" : ""}${s.last ? " · last reading " + ago(new Date(s.last * 1000).toISOString()) : ""}</span>`,
                  { className: "site-tip", direction: "top", offset: [0, -6] });
    m.on("click", () => openSite(s.id));
    m.addTo(layer);
    S.markers[s.id] = m;
    addFlag(s);
    onMap++;
  }
  layoutStacks();
  $("#shown").textContent = `${fmtInt(onMap)} on map`;
  $("#live-n").textContent = `(${fmtInt(S.sites.filter(isLive).length)})`;
  const ul = $("#nomap"); ul.textContent = "";
  nomap.sort((a, b) => a.source.localeCompare(b.source) || a.name.localeCompare(b.name)).slice(0, 400).forEach((s) => {
    const li = el("li"); li.append(el("span", {}, s.name), el("span", { class: "muted" }, s.source));
    li.addEventListener("click", () => openSite(s.id)); ul.append(li);
  });
  $("#nomap-n").textContent = `(${fmtInt(nomap.length)})`;
}

// ------------------------------------------------------------------ warnings and alarms
// a triangle (warning) or octagon (alarm) above the site's dot: shape as well as colour tells them apart
const warnOf = (id) => S.warn.sites[id];
function flagIcon(level) {
  const c = SocaThresholds.color(level), edge = theme() === "light" ? "#fff" : "#0b0d14", ink = theme() === "light" ? "#fff" : "#0b0d14";
  const shape = level === "alarm" ? "M8 1h8l6 6v8l-6 6H8l-6-6V7z" : "M12 1.5 23 21H1z";
  return L.divIcon({ className: `flag ${level}`, iconSize: [26, 24], iconAnchor: [13, 30],
    html: `<svg viewBox="0 0 24 22"><path d="${shape}" fill="${c}" stroke="${edge}" stroke-width="1.5" stroke-linejoin="round"/><path d="M12 ${level === "alarm" ? 5 : 8}v${level === "alarm" ? 7 : 6}M12 ${level === "alarm" ? 15.6 : 17}v.6" stroke="${ink}" stroke-width="2.4" stroke-linecap="round"/></svg>` });
}
function warnLine(i) {
  const at = new Date(i.time).toLocaleString("en-GB", { day: "numeric", month: "short", ...(i.period === "1d" && i.how === "direct" || i.how === "max" ? { timeZone: "UTC" } : { hour: "2-digit", minute: "2-digit" }) });
  return `${i.long_name}: ${fmtVal(i.value)} ${i.unit} (${[SocaThresholds.when(i), at].filter(Boolean).join(", ")}) is above the ${i.label} of ${fmtVal(i.threshold)}` + (i.persist > 1 ? `, ${i.persist} ${i.period === "1d" ? "days" : "hours"} in a row` : "");
}
function addFlag(s) {
  const w = warnOf(s.id); if (!w) return;
  const m = L.marker([s.lat, s.lon], { icon: flagIcon(w.level), zIndexOffset: w.level === "alarm" ? 2000 : 1000, keyboard: true, alt: `${w.level}: ${s.name}` });
  m.bindTooltip(`<b>${w.level === "alarm" ? "Alarm" : "Warning"}: ${esc(s.name)}</b>${w.items.slice(0, 4).map((i) => `<br>${esc(warnLine(i))}`).join("")}`,
                { className: "site-tip warn-tip", direction: "top", offset: [0, -28] });
  m.on("click", () => openSite(s.id, w.items[0].series));
  m.addTo(layer); S.flags[s.id] = m;
}
// every warning is listed here, also for sites the filters hide and sites without coordinates
function drawWarnings() {
  const box = $("#warn"), w = S.warn; box.hidden = false; box.textContent = "";
  if (w.error) { box.append(el("p", { class: "muted" }, "Warnings could not be loaded.")); return; }
  if (!w.generated) { box.append(el("p", { class: "muted" }, "Checking warning thresholds…")); return; }
  const list = Object.entries(w.sites).sort((a, b) => (b[1].level === "alarm") - (a[1].level === "alarm") || a[1].name.localeCompare(b[1].name));
  const na = list.filter(([, s]) => s.level === "alarm").length, nw = list.length - na;
  const head = list.length ? [na && `${na} alarm${na > 1 ? "s" : ""}`, nw && `${nw} warning${nw > 1 ? "s" : ""}`].filter(Boolean).join(" · ") : "No warnings or alarms";
  const det = el("details", S.warnOpen ? { open: "" } : {}), sum = el("summary", { class: na ? "alarm" : nw ? "warning" : "" }, head);
  det.addEventListener("toggle", () => { S.warnOpen = det.open; });
  det.append(sum);
  const ul = el("ul");
  for (const [id, s] of list) {
    const b = el("button", { type: "button", class: s.level }); b.append(el("b", {}, s.name), ...s.items.map((i) => el("span", {}, warnLine(i))));
    b.addEventListener("click", () => S.byId[id] && openSite(id, s.items[0].series));
    ul.append(el("li", {})); ul.lastChild.append(b);
  }
  det.append(ul, el("p", { class: "muted" }, `${fmtInt(w.fresh)} of ${fmtInt(w.series)} series with thresholds have recent readings. Computed here from provisional data, not an official warning.`));
  box.append(det);
}
async function loadWarnings() {
  try { const req = firstWarnings || fetch("/api/sensors/warnings"); firstWarnings = null;
    S.warn = await req.then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }); }
  catch (e) { S.warn = { sites: {}, error: true }; }
  drawWarnings(); drawMap(); if (S.detail) drawSeriesList();
}

const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function drawLegend() {
  const L_ = $("#legend"); L_.textContent = "";
  Object.entries(S.domainColor).forEach(([d, c]) => {
    const sp = el("span"); const sw = el("i", { class: "sw" }); sw.style.background = c; sw.style.color = c;
    sp.append(sw, domainLabel(d)); L_.append(sp);
  });
  const hint = el("span"); hint.textContent = "● sensor  ○ model / satellite  ◌ approximate position  ▲ warning  ⯃ alarm"; L_.append(hint);
}

// ------------------------------------------------------------------ tree
function buildTree() {
  const root = {};
  for (const s of S.sites) for (const [src, g] of s.leaves) {
    const path = [s.category, s.domain, src, g];
    let n = root;
    path.forEach((p, i) => {
      n[p] = n[p] || { _sites: new Set(), _key: path.slice(0, i + 1).join("|") };
      n[p]._sites.add(s.id);
      n = n[p];
    });
  }
  return root;
}
function leavesUnder(key) {
  const out = [];
  for (const s of S.sites) for (const l of s.leaves) { const k = leafKey(s, l); if (k === key || k.startsWith(key + "|")) out.push(k); }
  return out;
}
function drawTree() {
  const tree = buildTree();
  const box = $("#tree"); box.textContent = "";
  const render = (node, lvl) => {
    const ul = el("ul");
    const keys = Object.keys(node).filter((k) => !k.startsWith("_"));
    keys.sort((a, b) => lvl === 0 ? CAT_ORDER.indexOf(a) - CAT_ORDER.indexOf(b) : node[b]._sites.size - node[a]._sites.size || a.localeCompare(b));
    for (const k of keys) {
      const n = node[k], key = n._key, isLeaf = lvl === 3;
      const li = el("li", { class: "lvl" + lvl, role: "treeitem" });
      const row = el("div", { class: "node" });
      const tw = el("span", { class: "tw" + (isLeaf ? " leaf" : "") + (S.open.has(key) ? " open" : "") }, "›");
      const leaves = leavesUnder(key);
      const on = leaves.filter((x) => S.checked.has(x)).length;
      const cb = el("input", { type: "checkbox" });
      cb.checked = on === leaves.length; cb.indeterminate = on > 0 && on < leaves.length;
      cb.addEventListener("change", () => { leaves.forEach((x) => cb.checked ? S.checked.add(x) : S.checked.delete(x)); saveFilter(); drawTree(); drawMap(); });
      row.append(tw, cb);
      if (lvl === 1) { const sw = el("i", { class: "sw" }); sw.style.background = S.domainColor[k]; row.append(sw); }
      const lbl = el("span", { class: "lbl", title: k }, lvl === 1 ? domainLabel(k) : k);
      row.append(lbl, el("span", { class: "cnt" }, fmtInt(n._sites.size)));
      const toggle = () => { if (isLeaf) return; S.open.has(key) ? S.open.delete(key) : S.open.add(key); drawTree(); };
      tw.addEventListener("click", toggle); lbl.addEventListener("click", toggle);
      li.append(row);
      if (!isLeaf && S.open.has(key)) li.append(render(n, lvl + 1));
      ul.append(li);
    }
    return ul;
  };
  box.append(render(tree, 0));
}
function saveFilter() { localStorage.setItem("soca-sensor-off", JSON.stringify(allLeaves().filter((k) => !S.checked.has(k)))); }
const allLeaves = () => [...new Set(S.sites.flatMap((s) => s.leaves.map((l) => leafKey(s, l))))];

// ------------------------------------------------------------------ drawer
// every load gets a number; only the newest one may draw (no stale data from slow responses)
let siteReq = 0, chartReq = 0;
function chartPlaceholder(msg) {
  chartReq++;   // invalidates chart responses still in flight
  if (S.chart) { S.chart.destroy(); S.chart = null; }
  const box = $("#chart"); box.textContent = "";
  box.append(el("div", { class: "empty muted" }, msg));
  $("#chart-sub").textContent = "";
}

async function openSite(id, seriesId) {
  const s = S.byId[id];
  const my = ++siteReq;
  const prev = S.site?.id;
  S.site = s; $("#drawer").hidden = false;
  if (prev && S.markers[prev]) S.markers[prev].setStyle(markerStyle(S.byId[prev], false));
  if (S.markers[id]) { S.markers[id].setStyle(markerStyle(s, true)); S.markers[id].bringToFront(); }
  if (s.lat != null && !map.getBounds().contains([s.lat, s.lon])) map.panTo([s.lat, s.lon]);
  setTimeout(() => map.invalidateSize(), 50);
  $("#site-head").innerHTML = `<h2 class="site-title">${esc(s.name)}</h2><p class="muted small">Loading series…</p>`;
  // drop everything of the previous site before the new data arrives
  S.detail = null; S.seriesId = null;
  $("#series").textContent = ""; $("#series-n").textContent = ""; $("#chart-title").textContent = "";
  chartPlaceholder("Loading…");
  let d;
  try { d = await fetch(`/api/sensors/site?id=${encodeURIComponent(id)}`).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }); }
  catch (e) { if (my === siteReq) { $("#site-head").querySelector("p").textContent = `Could not load this site (${e.message}).`; chartPlaceholder(""); } return; }
  if (my !== siteReq) return;   // user clicked elsewhere meanwhile
  S.detail = d;
  renderSite(d);
  const pick = seriesId && d.series.find((x) => x.id === seriesId) ? seriesId
    : (warnOf(id)?.items[0].series || d.series.find((x) => x.latest_value != null)?.id || d.series[0]?.id);
  if (pick && (S.seriesId !== pick || prev !== id)) selectSeries(pick);
  location.hash = `site=${encodeURIComponent(id)}` + (pick ? `&s=${encodeURIComponent(pick)}` : "");
}

function renderSite(d) {
  const facts = [(d.sources || [d.source]).join(" + "), d.category, domainLabel(d.domain)];
  if (d.lat != null) facts.push((d.approx ? "≈ " : "") + `${d.lat.toFixed(4)}, ${d.lon.toFixed(4)}` + (d.approx ? " (approximate: settlement)" : ""));
  if (d.elevation != null) facts.push(`${Math.round(d.elevation)} m`);
  Object.values(d.extra || {}).forEach((v) => facts.push(String(v)));
  // semantic layer: where the series measure (outdoor air, river water, ...) and what kind of data
  const settings = [...new Set(d.series.map((x) => x.setting).filter(Boolean))];
  const outdoor = d.series.some((x) => x.outdoor === "yes"), indoor = d.series.some((x) => x.outdoor === "no");
  if (settings.length) facts.push((outdoor && !indoor ? "outdoor · " : indoor && !outdoor ? "indoor · " : "") + settings.slice(0, 4).join(", ") + (settings.length > 4 ? " …" : ""));
  const kinds = [...new Set(d.series.map((x) => x.kind).filter(Boolean))];
  if (kinds.length) facts.push(kinds.join(" + "));
  const head = $("#site-head"); head.textContent = "";
  head.append(el("h2", { class: "site-title" }, d.name));
  const f = el("div", { class: "site-facts" });
  facts.forEach((t, i) => { const p = el("span", { class: "pill" }); if (i === 0) { const sw = el("i", { class: "sw" }); sw.style.background = S.domainColor[d.domain]; p.append(sw); } p.append(t); f.append(p); });
  head.append(f);
  $("#series-n").textContent = `(${d.series.length})`;
  drawSeriesList();
}

function drawSeriesList() {
  const d = S.detail; if (!d) return;
  const q = $("#series-filter").value.trim().toLowerCase();
  const box = $("#series"); box.textContent = "";
  d.series.filter((x) => !q || `${x.location || ""} ${x.long_name || ""} ${x.variable} ${x.quantity || ""} ${x.setting || ""} ${x.group} ${x.id} ${x.statistic}`.toLowerCase().includes(q)).slice(0, 500).forEach((x) => {
    const r = el("div", { class: "srow" + (x.id === S.seriesId ? " on" : ""), title: semTip(x) });
    const wi = warnOf(d.id)?.items.find((i) => i.series === x.id);
    const stale = x.latest_time && (Date.now() - new Date(x.latest_time).getTime()) > 3 * 864e5;
    r.append(el("div", { class: "var" }, (x.location ? x.location + " · " : "") + (x.long_name || x.variable) + (x.statistic && !x.variable.includes(x.statistic) ? ` · ${x.statistic}` : "")),
             el("div", { class: "val" + (x.latest_ok === false ? " bad" : wi ? " " + wi.level : "") }, x.latest_value != null ? `${fmtVal(x.latest_value)} ${x.unit || ""}` + (x.latest_ok === false ? " ⚠" : "") : "—"),
             el("div", { class: "grp" }, [x.variable !== x.long_name ? x.variable : "", x.setting, x.source, x.group, x.freq].filter(Boolean).join(" · ")),
             el("div", { class: "when" + (stale ? " stale" : "") }, x.latest_time ? ago(x.latest_time) : "no data"));
    if (wi) r.append(el("div", { class: "wline " + wi.level }, `${wi.level === "alarm" ? "Alarm" : "Warning"}: ${warnLine(wi).replace(`${wi.long_name}: `, "")}`));
    r.addEventListener("click", () => selectSeries(x.id));
    box.append(r);
  });
}

function rangeText(x) {   // plausible range from the semantic layer
  const lo = x?.valid_min, hi = x?.valid_max;
  if (lo == null && hi == null) return "";
  return `${lo == null ? "−∞" : fmtVal(lo)} … ${hi == null ? "∞" : fmtVal(hi)}${x.unit ? " " + x.unit : ""}`;
}
function semTip(x) {
  return [x.long_name, x.quantity && `quantity: ${x.quantity}`, x.setting && `setting: ${x.setting}` + (x.outdoor ? ` (outdoor: ${x.outdoor})` : ""),
          x.kind && `data: ${x.kind}`, rangeText(x) && `plausible range: ${rangeText(x)}`,
          x.latest_ok === false && "latest value is outside the plausible range", x.id].filter(Boolean).join("\n");
}

// ------------------------------------------------------------------ chart
async function selectSeries(id) {
  S.seriesId = id;
  drawSeriesList();
  const x = S.detail?.series.find((v) => v.id === id);
  if (S.site) location.hash = `site=${encodeURIComponent(S.site.id)}&s=${encodeURIComponent(id)}`;
  $("#chart-title").textContent = x ? `${x.long_name || x.variable}${x.unit ? " [" + x.unit + "]" : ""}` : id;
  await loadChart();
}

async function loadChart(quiet) {   // quiet: background refresh of the same series and range
  const id = S.seriesId; if (!id) return;
  if (!quiet) chartPlaceholder("Loading readings…");
  const my = ++chartReq;
  const x = S.detail?.series.find((v) => v.id === id);
  const lastIso = x?.last || x?.latest_time;
  const end = lastIso ? new Date(lastIso.endsWith("Z") || lastIso.includes("+") ? lastIso : lastIso + "Z") : new Date();
  const qs = new URLSearchParams({ id, max: String(Math.min(4000, Math.max(600, $("#chart").clientWidth * 2))) });
  if (S.range) qs.set("start", new Date(end.getTime() - S.range * 864e5).toISOString().slice(0, 19));
  let d;
  try { d = await fetch(`/api/sensors/series?${qs}`).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }); }
  catch (e) { if (my === chartReq && !quiet) chartPlaceholder(`Could not load readings (${e.message}).`); return; }
  if (my !== chartReq || S.seriesId !== id) return;   // a newer request (series, range, site) superseded this one
  $("#chart-sub").textContent = d.n ? ` · ${fmtInt(d.n)} readings` + (d.aggregated ? ` · shown as ${Math.round(d.bucket_s / 3600 * 10) / 10} h means with min–max band` : "")
    + (rangeText(x) ? ` · plausible ${rangeText(x)}` : "") + (d.n_out ? ` · ${fmtInt(d.n_out)} outside, hidden` : "") : "";
  drawChart(d, x);
}

function drawChart(d, meta) {
  const box = $("#chart");
  if (S.chart) { S.chart.destroy(); S.chart = null; }
  box.textContent = "";
  if (!d.t?.length) { box.append(el("div", { class: "empty muted" }, "No readings in this range.")); return; }
  const dark = theme() === "dark";
  const c = dark ? "#22d3ee" : "#0891b2", band = dark ? "rgba(139,92,246,.22)" : "rgba(124,58,237,.16)";
  const axis = { stroke: dark ? "#8b90a3" : "#5b6478", grid: { stroke: dark ? "rgba(255,255,255,.06)" : "rgba(15,23,42,.07)" },
                 ticks: { stroke: dark ? "rgba(255,255,255,.1)" : "rgba(15,23,42,.12)" }, font: "11px JetBrains Mono, monospace" };
  const unit = meta?.unit || "", ths = meta?.thresholds || d.series?.thresholds || [];
  const series = [{}, { label: meta?.long_name || meta?.variable || "value", stroke: c, width: 1.6, points: { show: d.t.length < 120 },
                         value: (u, v) => v == null ? "—" : `${fmtVal(v)} ${unit}` }];
  const data = [d.t, d.v];
  let bands;
  if (d.aggregated) {
    series.push({ label: "min", stroke: "transparent", value: (u, v) => fmtVal(v) }, { label: "max", stroke: "transparent", value: (u, v) => fmtVal(v) });
    data.push(d.lo, d.hi);
    bands = [{ series: [3, 2], fill: band }];
  }
  const opts = { width: box.clientWidth, height: 260, series, bands, cursor: { drag: { x: true, y: false } },
                 axes: [{ ...axis }, { ...axis, size: 60, values: (u, vals) => vals.map(fmtVal) }],
                 scales: { x: { time: true }, ...(ths.length ? { y: { range: SocaThresholds.range(ths) } } : {}) },
                 legend: { live: true }, plugins: [SocaThresholds.plugin(ths, unit)] };
  S.chart = new uPlot(opts, data, box);
  const note = SocaThresholds.note(ths, unit); if (note) box.append(note);
}

// ------------------------------------------------------------------ boot & refresh
async function loadSites(first) {
  const sites = await fetch("/api/sensors/sites").then((r) => r.json());
  S.sites = sites.sort((a, b) => a.name.localeCompare(b.name));
  S.byId = Object.fromEntries(S.sites.map((s) => [s.id, s]));
  const domains = [...new Set(S.sites.map((s) => s.domain))].sort();
  const pal = PALETTES[theme()];
  S.domainColor = Object.fromEntries(domains.map((d, i) => [d, pal[i % pal.length]]));
  if (first) {
    const off = new Set(JSON.parse(localStorage.getItem("soca-sensor-off") || "null") ||
      allLeaves().filter((k) => /^(Models|National|Published)/.test(k)));
    allLeaves().forEach((k) => { if (!off.has(k)) S.checked.add(k); });
  } else {   // keep choices, switch on leaves that are new since the last load
    const known = new Set(JSON.parse(localStorage.getItem("soca-sensor-known") || "[]"));
    allLeaves().forEach((k) => { if (!known.has(k)) S.checked.add(k); });
  }
  localStorage.setItem("soca-sensor-known", JSON.stringify(allLeaves()));
  const n = S.sites.reduce((a, s) => a + s.n, 0);
  $("#updated").textContent = `${fmtInt(S.sites.length)} sites · ${fmtInt(n)} series`;
  drawTree(); drawMap(); drawLegend();
}

async function refreshOpen() {   // new data keeps arriving: refresh the open site and chart
  if (!S.site || !S.detail) return;
  const my = siteReq;
  const d = await fetch(`/api/sensors/site?id=${encodeURIComponent(S.site.id)}`).then((r) => r.json()).catch(() => null);
  if (!d || my !== siteReq || S.site?.id !== d.id) return;
  S.detail = d; drawSeriesList();
  if (S.seriesId) loadChart(true);
}

$("#search").addEventListener("input", (e) => { S.search = e.target.value.trim().toLowerCase(); drawMap(); });
$("#series-filter").addEventListener("input", drawSeriesList);
$("#live-only").checked = S.liveOnly;
$("#live-only").addEventListener("change", (e) => {
  S.liveOnly = e.target.checked; localStorage.setItem("soca-sensor-live", S.liveOnly ? "1" : "0"); drawTree(); drawMap();
});
$("#all-on").addEventListener("click", () => { allLeaves().forEach((k) => S.checked.add(k)); saveFilter(); drawTree(); drawMap(); });
$("#all-off").addEventListener("click", () => { S.checked.clear(); saveFilter(); drawTree(); drawMap(); });
$("#close").addEventListener("click", () => {
  $("#drawer").hidden = true; if (S.site && S.markers[S.site.id]) S.markers[S.site.id].setStyle(markerStyle(S.site, false));
  S.site = null; S.seriesId = null; history.replaceState(null, "", location.pathname); setTimeout(() => map.invalidateSize(), 50);
});
document.querySelectorAll("#ranges button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("#ranges button").forEach((x) => x.classList.toggle("on", x === b));
  S.range = +b.dataset.r; loadChart();
}));
$("#theme").addEventListener("click", () => {
  const next = theme() === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next; localStorage.setItem("soca-theme", next);
  setTiles();
  const pal = PALETTES[next];
  Object.keys(S.domainColor).forEach((d, i) => (S.domainColor[d] = pal[i % pal.length]));
  drawTree(); drawMap(); drawLegend(); drawMask(); drawHeat(); drawHeatBox(); drawWarnings(); if (S.detail) renderSite(S.detail); if (S.seriesId) loadChart(true);
});
let rt; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => S.seriesId && loadChart(true), 250); });

(async () => {
  drawWarnings();
  await loadSites(true);
  loadWarnings();
  setInterval(loadWarnings, 5 * 60000);
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("site") && S.byId[h.get("site")]) openSite(h.get("site"), h.get("s"));
  setInterval(refreshOpen, 60000);
  setInterval(() => loadSites(false), 10 * 60000);
})();
