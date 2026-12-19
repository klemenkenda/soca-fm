"use strict";
// SOČA·FM data catalogue: all sources (search, browse graph, table) → one source (provenance, coverage, profile, variables, series, metadata, access).
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  for (const k of kids) if (k != null) e.append(k instanceof Node ? k : String(k));
  return e;
};
const SVG = "http://www.w3.org/2000/svg";
const sv = (tag, attrs = {}) => { const e = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
const CAT_ORDER = ["In-situ sensors", "Published datasets", "Satellite", "Models & reanalysis", "National & statistics"];
const theme = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
const cssVar = (name) => getComputedStyle($(".viz")).getPropertyValue(name).trim();
const catColor = (c) => cssVar(`--series-${Math.max(0, CAT_ORDER.indexOf(c)) + 1}`);

// ------------------------------------------------------------------ formatting
const fmtInt = (n) => (n == null ? "—" : Math.round(n).toLocaleString("en-US"));
function fmtShort(n) {
  if (n == null) return "—";
  const a = Math.abs(n);
  if (a >= 1e9) return (n / 1e9).toFixed(a >= 1e10 ? 0 : 1) + " B";
  if (a >= 1e6) return (n / 1e6).toFixed(a >= 1e7 ? 0 : 1) + " M";
  if (a >= 1e4) return (n / 1e3).toFixed(0) + " k";
  return fmtInt(n);
}
// row counts: three decimals, so growth between scans is visible
function fmtRows(n) {
  if (n == null) return "—";
  const [d, u] = n >= 1e9 ? [1e9, " B"] : n >= 1e6 ? [1e6, " M"] : n >= 1e3 ? [1e3, " k"] : [1, ""];
  return d === 1 ? String(Math.round(n)) : (n / d).toFixed(3) + u;
}
function fmtBytes(b) {
  if (b == null) return "—";
  const u = ["B", "kB", "MB", "GB", "TB"]; let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return (b >= 100 || i === 0 ? b.toFixed(0) : b.toFixed(1)) + " " + u[i];
}
function fmtNum(v) {
  if (v == null || Number.isNaN(v)) return "—";
  const a = Math.abs(v);
  if (a !== 0 && (a >= 1e6 || a < 1e-3)) return v.toExponential(2);
  return Number(v.toPrecision(4)).toLocaleString("en-US", { maximumFractionDigits: 4 });
}
function fmtDur(s) {
  if (s == null || Number.isNaN(s)) return "—";
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s < 86400 * 2) return `${+(s / 3600).toFixed(1)} h`;
  if (s < 86400 * 60) return `${+(s / 86400).toFixed(1)} d`;
  if (s < 86400 * 730) return `${+(s / 86400 / 30.44).toFixed(1)} mo`;
  return `${+(s / 86400 / 365.25).toFixed(1)} y`;
}
const fmtDate = (iso) => (iso ? String(iso).slice(0, 10) : "—");
const pct = (x) => (x == null ? "—" : `${(x * 100).toFixed(x > 0.995 || x < 0.005 ? 0 : 1)} %`);
async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 120)}`);
  return r.json();
}

// ------------------------------------------------------------------ tooltip (built from text nodes only)
const tip = $("#tip");
function showTip(ev, title, lines) {
  tip.textContent = "";
  tip.append(el("b", {}, title), ...lines.filter(Boolean).map((l) => el("span", {}, l)));
  tip.hidden = false;
  const x = Math.min(ev.clientX + 14, innerWidth - tip.offsetWidth - 8);
  const y = ev.clientY + 16 + tip.offsetHeight > innerHeight ? ev.clientY - tip.offsetHeight - 10 : ev.clientY + 16;
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
function hover(node, fn) {
  node.addEventListener("mousemove", (ev) => { const [t, l] = fn(); showTip(ev, t, l); });
  node.addEventListener("mouseleave", () => (tip.hidden = true));
}

// ------------------------------------------------------------------ state & routing
const S = { all: null, sortAll: { k: "rows", desc: true }, src: null, detail: null,
            ser: { q: "", variable: "", sort: "series_id", desc: false, offset: 0, limit: 50 }, rows: [], sel: null,
            range: 0, charts: {} };

function route() {
  const h = new URLSearchParams(location.hash.slice(1));
  const src = h.get("source");
  tip.hidden = true;
  if (src) openSource(src, h.get("series"));
  else showAll(h);
}
addEventListener("hashchange", route);

// ------------------------------------------------------------------ all sources
function showAll(h) {
  $("#view-src").hidden = true; $("#view-all").hidden = false;
  S.src = null;
  document.title = "SOČA·FM — data catalogue";
  if (S.all) renderAll();
  restoreBrowse(h);
}

function renderAll() {
  const { sources, totals } = S.all;
  const withData = sources.filter((s) => s.rows);
  const firsts = withData.map((s) => s.first).filter(Boolean).sort();
  const profiled = sources.filter((s) => s.profile).length;
  const tiles = [
    ["Sources", fmtInt(sources.length), `${withData.length} with data`],
    ["Time series", fmtShort(totals.series), "distinct series"],
    ["Rows", fmtRows(totals.rows), "observations stored"],
    ["On disk", fmtBytes(totals.size_bytes), `${fmtInt(totals.files)} files`],
    ["Earliest data", firsts[0] ? firsts[0].slice(0, 4) : "—", firsts[0] ? `from ${firsts[0]}` : ""],
    ["Profiled", `${profiled}/${withData.length}`, "sources with analysis"],
  ];
  $("#tiles-all").replaceChildren(...tiles.map(([k, v, s]) => el("div", { class: "tile" }, el("p", { class: "k" }, k), el("p", { class: "v" }, v), el("p", { class: "s" }, s))));
  // filters
  const cats = [...new Set(sources.map((s) => s.category))].sort((a, b) => CAT_ORDER.indexOf(a) - CAT_ORDER.indexOf(b));
  const doms = [...new Set(sources.map((s) => s.domain).filter(Boolean))].sort();
  fillSelect($("#src-cat"), cats, "All categories");
  fillSelect($("#src-dom"), doms, "All domains");
  drawSourceTable();
}

function fillSelect(sel, values, allLabel) {
  const cur = sel.value;
  sel.replaceChildren(el("option", { value: "" }, allLabel), ...values.map((v) => el("option", { value: v }, v)));
  if (values.includes(cur)) sel.value = cur;
}

function drawCoverage(c) {   // one source: first–last timestamp per variable
  const box = $("#coverage"), rows = (c?.items || []).slice().sort((a, b) => a.first.localeCompare(b.first) || b.n - a.n);
  $("#sec-cov").hidden = !rows.length;
  if (!rows.length) return;
  $("#cov-n").textContent = c.total > rows.length ? `${rows.length} largest of ${fmtInt(c.total)} variables` : "";
  const t = (d) => Date.parse(d + "T00:00:00Z"), color = catColor(S.detail.category);
  const t0 = Math.min(...rows.map((s) => t(s.first))), t1 = Math.max(Date.now(), ...rows.map((s) => t(s.last)));
  const W = Math.max(640, box.clientWidth), L = 300, R = 16, RH = 22, top = 8, H = top + rows.length * RH + 26;
  const x = (ms) => L + (ms - t0) / Math.max(1, t1 - t0) * (W - L - R);
  const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": "Coverage of each variable over time" });
  const y0 = new Date(t0).getUTCFullYear(), y1 = new Date(t1).getUTCFullYear();
  const span = y1 - y0, step = span > 60 ? 10 : span > 25 ? 5 : span > 10 ? 2 : 1;
  for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step) {
    const xx = x(Date.UTC(y, 0, 1));
    if (xx < L) continue;
    svg.append(sv("line", { x1: xx, x2: xx, y1: top - 4, y2: H - 22, class: "gridline" }));
    const tx = sv("text", { x: xx, y: H - 8, "text-anchor": "middle", class: "ax" }); tx.textContent = y; svg.append(tx);
  }
  const now = x(Date.now());
  svg.append(sv("line", { x1: now, x2: now, y1: top - 4, y2: H - 22, stroke: "var(--muted)", "stroke-dasharray": "3 3" }));
  rows.forEach((s, i) => {
    const y = top + i * RH, g = sv("g", { class: s.variable ? "row" : "" });
    g.append(sv("rect", { x: 0, y, width: W, height: RH, class: "hit", rx: 6 }));
    const lbl = sv("text", { x: L - 10, y: y + RH / 2 + 4, "text-anchor": "end" });
    lbl.textContent = s.label.length > 44 ? s.label.slice(0, 43) + "…" : s.label; g.append(lbl);
    const a = x(t(s.first)), b = Math.max(a + 4, x(t(s.last)));
    g.append(sv("rect", { x: a, y: y + 5, width: b - a, height: RH - 10, rx: 4, fill: color }));
    hover(g, () => [s.label, [s.variable, `${s.first} → ${s.last}`, `${fmtInt(s.n)} series`]]);
    if (s.variable) g.addEventListener("click", () => listVariable(s.variable));
    svg.append(g);
  });
  box.replaceChildren(svg);
}
function listVariable(v) {
  const sel = $("#ser-var");
  if (![...sel.options].some((o) => o.value === v)) sel.append(el("option", { value: v }, v));
  sel.value = v; S.ser.variable = v; S.ser.offset = 0; loadSeries();
  $("#sec-series").scrollIntoView({ behavior: "smooth" });
}

// ------------------------------------------------------------------ browse: text search + graph over all sources
const DIMS = ["theme", "quantity", "source", "item"];
const DIM_LABEL = { theme: "Theme", quantity: "Quantity", source: "Source", item: "Variable" };
// a column lists its alternatives: its own selection and the ones that depend on it do not narrow it
const SKIP = { theme: ["theme", "quantity", "item"], quantity: ["quantity", "item"], source: ["source", "item"], item: ["item"] };
const COL_MAX = 24;
const B = { q: "", sel: {}, groups: null, total: 0, rows: [], open: null };
const catOf = (src) => S.all?.sources.find((s) => s.source === src)?.category;
const itemLabel = (id) => B.groups?.find((g) => g.item === id)?.label || id.slice(id.indexOf(":") + 1);

function browseHash() {
  const p = new URLSearchParams();
  if (B.q) p.set("q", B.q);
  for (const d of DIMS) if (B.sel[d]) p.set(d === "source" ? "from" : d, B.sel[d]);   // "source" opens the source page
  if (B.open) p.set("s", B.open.series_id);
  return p.toString();
}
const saveBrowse = () => history.replaceState(null, "", "#" + browseHash());

let bReq = 0;
async function loadBrowse(more) {
  const my = ++bReq;
  const qs = new URLSearchParams({ q: B.q, ...B.sel, offset: more ? B.rows.length : 0, limit: 25 });
  let r;
  $("#b-n").textContent = "Searching…";
  try { r = await getJSON(`/api/catalogue/browse?${qs}`); }
  catch (e) { if (my === bReq) $("#b-n").textContent = `Search failed (${e.message}).`; return; }
  if (my !== bReq) return;
  B.groups = r.groups; B.total = r.total; B.rows = more ? B.rows.concat(r.rows) : r.rows;
  drawBrowse();
  drawSourceTable();
}

function pickNode(dim, value) {
  if (B.sel[dim] === value) delete B.sel[dim];
  else {
    B.sel[dim] = value;
    if (dim === "item") B.sel.source = value.slice(0, value.indexOf(":"));
    // drop earlier choices that leave nothing together with this one
    const alive = () => (B.groups || []).some((g) => DIMS.every((d) => !B.sel[d] || g[d] === B.sel[d]));
    for (const d of ["item", "quantity", "source", "theme"]) if (d !== dim && B.sel[d] && !alive()) delete B.sel[d];
  }
  if (dim === "source" && !B.sel.source) delete B.sel.item;
  closeBrowsePanel();
  saveBrowse(); loadBrowse();
}

function drawBrowse() {
  const active = !!B.q || Object.keys(B.sel).length > 0;
  $("#b-n").textContent = `${fmtInt(B.total)} series${active ? " match" : ""}`;
  const chips = DIMS.filter((d) => B.sel[d]).map((d) => {
    const c = el("button", { type: "button", class: "pill", title: "Remove this filter" }, `${DIM_LABEL[d]}: ${d === "item" ? itemLabel(B.sel[d]) : B.sel[d]} ×`);
    c.addEventListener("click", () => pickNode(d, B.sel[d]));
    return c;
  });
  if (active) {
    const c = el("button", { type: "button", class: "pill" }, "Clear all");
    c.addEventListener("click", () => { B.q = ""; B.sel = {}; $("#b-q").value = ""; closeBrowsePanel(); saveBrowse(); loadBrowse(); });
    chips.push(c);
  }
  $("#b-chips").replaceChildren(...chips);
  drawGraph();
  $("#b-results").hidden = !active;
  $("#b-more").hidden = B.rows.length >= B.total;
  $("#b-table tbody").replaceChildren(...(B.rows.length ? B.rows.map((x) => {
    const open = el("button", { type: "button", class: "linkbtn" }, x.name || x.series_id);
    const tr = el("tr", { class: "click" + (B.open?.series_id === x.series_id ? " sel" : "") },
      el("td", {}, open, el("span", { class: "d mono" }, x.series_id)),
      el("td", {}, x.long_name || x.variable || "—", el("span", { class: "d" }, [x.unit, x.setting, x.kind].filter(Boolean).join(" · "))),
      el("td", { class: "nowrap" }, el("i", { class: "catdot", style: `background:${catColor(catOf(x.source))}` }), x.source),
      el("td", { class: "nowrap" }, x.freq || "—"), el("td", { class: "num" }, fmtInt(x.n)),
      el("td", { class: "date" }, fmtDate(x.first)), el("td", { class: "date" }, fmtDate(x.last)));
    tr.addEventListener("click", () => openBrowseSeries(x));
    return tr;
  }) : [el("tr", {}, el("td", { colspan: 7, class: "muted" }, "Nothing matches. Try fewer words or remove a filter."))]));
}

function drawGraph() {
  const box = $("#b-graph"), groups = B.groups || [];
  if (!groups.length) { box.replaceChildren(el("p", { class: "empty" }, "Nothing in the archive matches this search.")); return; }
  const fits = (g, skip) => DIMS.every((d) => (skip && SKIP[skip].includes(d)) || !B.sel[d] || g[d] === B.sel[d]);
  const few = (d) => new Set(groups.map((g) => g[d])).size <= COL_MAX;
  const focused = B.sel.theme || B.sel.quantity || B.sel.source || B.sel.item || B.q;
  const show = { theme: true, quantity: B.sel.theme || B.sel.quantity || B.sel.source || (B.q && few("quantity")), source: true,
                 item: B.sel.quantity || B.sel.source || (focused && few("item")) };
  const nodes = {};
  const cols = DIMS.filter((d) => show[d]).map((d) => {
    const by = new Map();
    for (const g of groups) if (fits(g, d)) {
      const v = by.get(g[d]) || { key: g[d], n: 0, label: d === "item" ? g.label : g[d], source: g.source };
      v.n += g.n; by.set(g[d], v);
    }
    const all = [...by.values()].sort((a, b) => b.n - a.n);
    const list = all.filter((v, i) => i < COL_MAX || v.key === B.sel[d]);
    nodes[d] = new Map();
    const col = el("div", { class: "gcol" }, el("h4", {}, DIM_LABEL[d]));
    list.forEach((v) => {
      const on = B.sel[d] === v.key;
      const b = el("button", { type: "button", class: "gnode" + (on ? " on" : B.sel[d] ? " off" : ""), "aria-pressed": on },
        d === "source" ? el("i", { class: "catdot", style: `background:${catColor(catOf(v.key))}` }) : null,
        el("span", {}, v.label), el("em", {}, fmtShort(v.n)));
      hover(b, () => [v.label, [d === "item" ? v.key : "", d === "source" ? catOf(v.key) : "", `${fmtInt(v.n)} series`, on ? "Click to remove" : "Click to follow"]]);
      b.addEventListener("click", () => { tip.hidden = true; pickNode(d, v.key); });
      b.addEventListener("mouseenter", () => trace(d, v.key));
      b.addEventListener("mouseleave", () => trace());
      nodes[d].set(v.key, b); col.append(b);
    });
    if (all.length > list.length) col.append(el("p", { class: "muted small" }, `+ ${fmtInt(all.length - list.length)} more: search to narrow down`));
    return col;
  });
  const svg = sv("svg", { "aria-hidden": "true" });
  box.replaceChildren(svg, ...cols);
  // links between neighbouring columns, from the groups that pass every filter
  const dims = DIMS.filter((d) => show[d]), links = [], o = box.getBoundingClientRect();
  for (let i = 0; i + 1 < dims.length; i++) {
    const [p, q] = [dims[i], dims[i + 1]], agg = new Map();
    for (const g of groups) if (fits(g) && nodes[p].has(g[p]) && nodes[q].has(g[q])) {
      const k = JSON.stringify([g[p], g[q]]), v = agg.get(k) || { p: g[p], q: g[q], n: 0, gs: [] };
      v.n += g.n; v.gs.push(g); agg.set(k, v);
    }
    for (const v of agg.values()) {
      const a = nodes[p].get(v.p).getBoundingClientRect(), b = nodes[q].get(v.q).getBoundingClientRect();
      const x1 = a.right - o.left, y1 = a.top + a.height / 2 - o.top, x2 = b.left - o.left, y2 = b.top + b.height / 2 - o.top, m = (x1 + x2) / 2;
      const src = p === "source" ? v.p : q === "source" ? v.q : null;
      const path = sv("path", { d: `M${x1},${y1}C${m},${y1} ${m},${y2} ${x2},${y2}`, "stroke-width": (1 + Math.log10(v.n + 1)).toFixed(1),
                                stroke: src ? catColor(catOf(src)) : "var(--muted)" });
      svg.append(path); links.push({ path, gs: v.gs });
    }
  }
  function trace(dim, key) {   // hovering a node lights up the paths through it
    svg.classList.toggle("tracing", !!dim);
    links.forEach((l) => l.path.classList.toggle("hot", !!dim && l.gs.some((g) => g[dim] === key)));
  }
}

function closeBrowsePanel() { $("#b-panel").hidden = true; B.open = null; }
function openBrowseSeries(x) {
  B.open = x; saveBrowse(); drawBrowse();
  showSeries($("#b-panel"), x, { key: "browse", isCurrent: () => B.open?.series_id === x.series_id,
    onClose: () => { closeBrowsePanel(); saveBrowse(); drawBrowse(); },
    link: el("a", { class: "btnlink", href: `#source=${encodeURIComponent(x.source)}&series=${encodeURIComponent(x.series_id)}` }, "Source page") });
}

let bTimer;
$("#b-q").addEventListener("input", () => { clearTimeout(bTimer); bTimer = setTimeout(() => { B.q = $("#b-q").value.trim(); closeBrowsePanel(); saveBrowse(); loadBrowse(); }, 250); });
$("#b-more").addEventListener("click", () => loadBrowse(true));

async function restoreBrowse(h) {   // state from the address: links and the back button keep working
  const sel = {};
  for (const d of DIMS) { const v = h.get(d === "source" ? "from" : d); if (v) sel[d] = v; }
  const q = h.get("q") || "", sid = h.get("s");
  if (B.groups && q === B.q && JSON.stringify(sel) === JSON.stringify(B.sel) && sid === (B.open?.series_id ?? null)) { drawBrowse(); return; }
  B.q = q; B.sel = sel; $("#b-q").value = q; closeBrowsePanel();
  await loadBrowse();
  if (!sid) return;
  const x = B.rows.find((r) => r.series_id === sid)
    || (await getJSON(`/api/catalogue/browse?${new URLSearchParams({ q: sid, limit: 50 })}`).catch(() => null))?.rows.find((r) => r.series_id === sid);
  if (x) openBrowseSeries(x);
}

function drawSourceTable() {
  if (!S.all) return;
  const q = B.q.toLowerCase(), hit = new Set((B.groups || []).map((g) => g.source)), cat = $("#src-cat").value, dom = $("#src-dom").value, lic = $("#src-lic").value;
  let list = S.all.sources.filter((s) => (!cat || s.category === cat) && (!dom || s.domain === dom)
    && (!lic || (s.provenance && (lic === "watch") === s.provenance.watch > 0))
    && (!q || hit.has(s.source) || `${s.source} ${s.description} ${s.domain} ${semText(s)} ${s.provenance?.publisher || ""} ${s.provenance?.licence || ""}`.toLowerCase().includes(q))
    && (!B.sel.source || B.sel.source === s.source));
  const { k, desc } = S.sortAll;
  const val = (s) => k === "completeness" ? s.profile?.median_completeness : k === "freq" ? s.profile?.freq : k === "kind" ? semText(s) : k === "publisher" ? s.provenance?.publisher : s[k];
  list = list.slice().sort((a, b) => {
    const x = val(a), y = val(b);
    if (x == null && y == null) return a.source.localeCompare(b.source);
    if (x == null) return 1; if (y == null) return -1;
    return (typeof x === "number" ? x - y : String(x).localeCompare(String(y))) * (desc ? -1 : 1);
  });
  $("#src-n").textContent = `${list.length} of ${S.all.sources.length}`;
  markSorted($("#src-table"), k, desc);
  $("#src-table tbody").replaceChildren(...list.map((s) => {
    const tr = el("tr", { class: "click" },
      el("td", {}, s.source, el("span", { class: "d" }, s.description || "")),
      licenceCell(s.provenance),
      el("td", { class: "nowrap" }, el("i", { class: "catdot", style: `background:${catColor(s.category)}` }), s.category, el("span", { class: "d" }, s.domain || "")),
      el("td", { class: "small", title: (s.semantic?.settings || []).join(", ") }, semText(s) || "—"),
      el("td", { class: "num" }, fmtInt(s.series)), el("td", { class: "num" }, fmtRows(s.rows)),
      el("td", { class: "num" }, fmtBytes(s.size_bytes)),
      el("td", { class: "date" }, s.first ? `${s.first} → ${s.last}` : "—"),
      el("td", {}, s.profile?.freq || "—"),
      el("td", { class: "num" }, meter(s.profile?.median_completeness)),
      el("td", { class: "small auth" }, s.auth || "open"));
    tr.addEventListener("click", () => (location.hash = `source=${encodeURIComponent(s.source)}`));
    return tr;
  }));
}

// ---- semantic layer (src/soca_fm/semantics.csv): what a variable is, where, and its plausible range
function semText(s) {   // source level: kinds of data + outdoor
  const m = s.semantic; if (!m) return "";
  return [m.kinds.join(" · "), m.outdoor.includes("yes") ? "outdoor" : m.outdoor.includes("no") ? "indoor" : ""].filter(Boolean).join(" · ");
}
function rangeText(x) {
  const lo = x?.valid_min, hi = x?.valid_max;
  if (lo == null && hi == null) return "—";
  return `${lo == null ? "−∞" : fmtNum(lo)} … ${hi == null ? "∞" : fmtNum(hi)}`;
}
function outCell(n, total) {
  if (n == null) return el("td", { class: "num muted" }, "—");
  return el("td", { class: "num" + (n ? " bad" : ""), title: n ? `${fmtInt(n)} readings outside the plausible range${total ? ` (${pct(n / total)})` : ""}` : "" }, n ? fmtShort(n) : "0");
}

function meter(x) {
  if (x == null) return "—";
  return el("span", { class: "meter" }, pct(x), el("i", {}, el("b", { style: `width:${Math.round(x * 100)}%` })));
}
function markSorted(table, k, desc) {
  table.querySelectorAll("th[data-k]").forEach((th) => {
    th.classList.toggle("sorted", th.dataset.k === k);
    th.classList.toggle("asc", th.dataset.k === k && !desc);
  });
}
$("#src-table thead").addEventListener("click", (e) => {
  const k = e.target.closest("th")?.dataset.k; if (!k) return;
  S.sortAll = { k, desc: S.sortAll.k === k ? !S.sortAll.desc : !["source", "publisher", "category", "domain", "auth", "freq", "first"].includes(k) };
  drawSourceTable();
});
["#src-cat", "#src-dom", "#src-lic"].forEach((s) => $(s).addEventListener("input", drawSourceTable));

// ------------------------------------------------------------------ one source
async function openSource(name, seriesId) {
  $("#view-all").hidden = true; $("#view-src").hidden = false;
  if (S.src !== name) {
    S.src = name; S.detail = null; S.sel = null;
    S.ser = { q: "", variable: "", sort: "series_id", desc: false, offset: 0, limit: 50 };
    $("#ser-q").value = "";
    $("#src-head").replaceChildren(el("h2", {}, name), el("p", {}, "Loading…"));
    scrollTo(0, 0);
    try { S.detail = await getJSON(`/api/catalogue/source?name=${encodeURIComponent(name)}`); }
    catch (e) { $("#src-head").replaceChildren(el("h2", {}, name), el("p", {}, `Could not load this source (${e.message}).`)); return; }
    if (S.src !== name) return;
    renderSource();
    getJSON(`/api/catalogue/coverage?name=${encodeURIComponent(name)}`).catch(() => null)
      .then((c) => { if (S.src === name && S.detail) { S.detail.coverage = c; drawCoverage(c); } });
    await loadSeries();
  }
  if (seriesId && seriesId !== S.sel?.series_id) selectSeries(seriesId);
}

function renderSource() {
  const d = S.detail, p = d.profile;
  document.title = `SOČA·FM — ${d.source}`;
  $("#src-head").replaceChildren(
    el("h2", {}, d.source),
    el("p", {}, d.description || ""),
    el("div", {},
      el("span", { class: "pill" }, el("i", { class: "catdot", style: `background:${catColor(d.category)}` }), d.category),
      d.domain ? el("span", { class: "pill" }, `domain: ${d.domain}`) : null,
      el("span", { class: d.auth ? "pill warn" : "pill" }, d.auth ? `credentials: ${d.auth}` : "no credentials needed"),
      d.module ? el("span", { class: "pill" }, `module: soca_fm.ingest.${d.module}`) : null));
  const tiles = [
    ["Series", fmtInt(d.series ?? p?.series), `${fmtInt(d.n_meta)} described in metadata`],
    ["Rows", fmtRows(d.rows ?? p?.rows), "observations"],
    ["On disk", fmtBytes(d.size_bytes), `${fmtInt(d.files)} files`],
    ["Coverage", d.first ? `${d.first.slice(0, 4)}–${d.last.slice(0, 4)}` : "—", d.first ? `${d.first} → ${d.last}` : ""],
    ["Typical step", p?.freq_counts?.[0]?.[0] || "—", p ? `${p.freq_counts.length} step types` : "no profile yet"],
    ["Completeness", p ? pct(p.median_completeness) : "—", "median over series"],
  ];
  $("#tiles-src").replaceChildren(...tiles.map(([k, v, s]) => el("div", { class: "tile" }, el("p", { class: "k" }, k), el("p", { class: "v" }, v), el("p", { class: "s" }, s))));
  renderProvenance(d.provenance);
  drawCoverage(d.coverage);
  renderProfile(p);
  renderVariables(p);
  renderMeta(d);
  renderAccess(d);
  const vars = p?.variables?.map((v) => v.variable) || [];
  fillSelect($("#ser-var"), [...new Set(vars)].sort(), "All variables");
  $("#ser-var").hidden = !vars.length;
}

// ---- exploratory analysis
function renderProfile(p) {
  const miss = $("#eda-missing");
  ["#eda-time", "#eda-dist", "#eda-quality"].forEach((s) => ($(s).hidden = !p));
  if (!p) {
    miss.hidden = false;
    miss.replaceChildren(el("h3", {}, "Exploratory analysis not built yet"),
      el("p", { class: "muted small" }, "The dashboard builds it in the background after the source's series store is ready " +
        "(python -m soca_fm.dashboard.profile). Metadata and series are listed below in the meantime."));
    return;
  }
  miss.hidden = true;
  const toT = (m) => Date.UTC(+m.slice(0, 4), +m.slice(5, 7) - 1, 1) / 1000;
  timeChart("rows", $("#ch-rows"), p.rows_per_month.map((r) => toT(r[0])), p.rows_per_month.map((r) => r[1]), "rows", true);
  timeChart("active", $("#ch-active"), p.active_per_month.map((r) => toT(r[0])), p.active_per_month.map((r) => r[1]), "active series", false);
  const nSeries = p.series || 1;
  hbars($("#d-freq"), p.freq_counts.slice(0, 8).map(([f, c]) => ({ label: f, value: c, tip: [f, [`${fmtInt(c)} series`, pct(c / nSeries)]] })));
  const ce = p.completeness_hist.edges;
  vbars($("#d-comp"), p.completeness_hist.counts.map((c, i) => ({ label: `${Math.round(ce[i] * 100)}`, value: c,
    tip: [`${Math.round(ce[i] * 100)}–${Math.round(ce[i + 1] * 100)} % complete`, [`${fmtInt(c)} series`]] })), "% complete");
  const le = p.length_hist.edges, lc = p.length_hist.counts;
  let lastLen = lc.length; while (lastLen > 1 && !lc[lastLen - 1]) lastLen--;
  vbars($("#d-len"), lc.slice(0, lastLen).map((c, i) => ({ label: fmtShort(le[i]), value: c,
    tip: [`${fmtShort(le[i])}${le[i + 1] ? "–" + fmtShort(le[i + 1] - 1) : "+"} readings`, [`${fmtInt(c)} series`]] })), "readings (from)");
  vbars($("#d-start"), p.start_years.map(([y, c]) => ({ label: String(y).slice(-2), value: c, tip: [`Started in ${y}`, [`${fmtInt(c)} series`]] })), "year");

  const lowComp = Math.round((p.completeness_hist.counts.slice(0, 5).reduce((a, b) => a + b, 0)));
  $("#q-tiles").replaceChildren(...[
    [pct(p.missing_rows / Math.max(1, p.rows)), `missing values (${fmtRows(p.missing_rows)} rows)`],
    [fmtInt(p.duplicate_timestamps), "duplicate timestamps"],
    [fmtInt(p.constant_series), "constant series"],
    ...(p.out_of_range_rows != null ? [[fmtShort(p.out_of_range_rows), `readings outside the plausible range (${fmtInt(p.out_of_range_series)} series)`]] : []),
    [fmtInt(lowComp), "series under 50 % complete"],
    [fmtInt(p.n_variables), "variables"],
    [p.built.replace("T", " ").slice(0, 16), `profile built in ${p.seconds} s`],
  ].map(([v, s]) => el("div", {}, el("b", {}, v), el("span", {}, s))));
  const list = (title, items, fn) => el("div", { class: "qlist" }, el("h4", {}, title),
    items.length ? el("ol", {}, ...items.map((r) => el("li", {}, seriesLink(r.series_id), el("span", {}, fn(r))))) : el("p", { class: "muted small" }, "None."));
  $("#q-lists").replaceChildren(
    list("Lowest completeness", p.lowest_completeness.slice(0, 8), (r) => `${pct(r.completeness)} of ${fmtInt(r.n)}`),
    list("Longest gaps", p.longest_gaps.slice(0, 8), (r) => `${fmtDur(r.max_gap_s)} (step ${fmtDur(r.step_s)})`),
    list("Constant value", p.constant.slice(0, 8), (r) => `${fmtInt(r.n)} readings`),
    ...(p.most_out_of_range ? [list("Outside plausible range", p.most_out_of_range.slice(0, 8),
      (r) => `${fmtInt(r.n_out)} of ${fmtInt(r.n)} (${fmtNum(r.min)} … ${fmtNum(r.max)} ${r.unit || ""})`)] : []));
}

function seriesLink(sid) {
  const a = el("a", { href: `#source=${encodeURIComponent(S.src)}&series=${encodeURIComponent(sid)}` }, sid);
  return a;
}

function timeChart(key, box, t, v, label, bars) {
  if (S.charts[key]) { S.charts[key].destroy(); S.charts[key] = null; }
  box.textContent = "";
  if (!t.length) { box.append(el("p", { class: "empty" }, "No data.")); return; }
  const axis = { stroke: cssVar("--muted"), grid: { stroke: cssVar("--grid") }, ticks: { stroke: cssVar("--grid") }, font: "11px JetBrains Mono, monospace" };
  const color = cssVar("--seq");
  const s = { label, stroke: color, width: 2, value: (u, x) => (x == null ? "—" : fmtInt(x)), points: { show: false } };
  if (bars) Object.assign(s, { fill: color, width: 0, paths: uPlot.paths.bars({ size: [0.86, 60], gap: 2 }) });
  else s.fill = cssVar("--seq-soft");
  const opts = { width: box.clientWidth, height: 220, series: [{ value: (u, x) => (x == null ? "—" : new Date(x * 1000).toISOString().slice(0, 7)) }, s],
    axes: [{ ...axis }, { ...axis, size: 56, values: (u, vals) => vals.map(fmtShort) }],
    scales: { x: { time: true }, y: { range: (u, mn, mx) => [0, mx * 1.05 || 1] } }, legend: { live: true }, cursor: { drag: { x: true, y: false } } };
  S.charts[key] = new uPlot(opts, [t, v], box);
}

function vbars(box, items, axisLabel) {
  const max = Math.max(1, ...items.map((i) => i.value));
  const showVals = items.length <= 12 && box.clientWidth / Math.max(1, items.length) >= 36;   // values only when they fit
  const bars = el("div", { class: "vbars" }, ...items.map((it) => {
    const b = el("div", { class: "b" }, showVals && it.value ? el("s", {}, fmtShort(it.value)) : null,
      el("i", { style: `height:${it.value ? Math.max(2, it.value / max * (showVals ? 84 : 100)) : 0}%` }));
    hover(b, () => it.tip);
    return b;
  }));
  const step = Math.ceil(items.length / 10);
  const ax = el("div", { class: "vaxis" }, ...items.map((it, i) => el("span", {}, i % step === 0 ? it.label : "")));
  box.replaceChildren(bars, ax, el("p", { class: "muted small", style: "margin:4px 0 0;text-align:center" }, axisLabel));
}

function hbars(box, items) {
  const max = Math.max(1, ...items.map((i) => i.value));
  box.replaceChildren(...items.map((it) => {
    const r = el("div", { class: "r" }, el("span", {}, it.label), el("div", {}, el("i", { style: `width:${it.value / max * 100}%` })), el("em", {}, fmtInt(it.value)));
    hover(r, () => it.tip);
    return r;
  }));
}

// ---- variables
function renderVariables(p) {
  const vars = p?.variables || [];
  $("#sec-vars").hidden = !vars.length;
  $("#vars-n").textContent = p && p.n_variables > vars.length ? `top ${vars.length} of ${p.n_variables} by rows` : vars.length ? `${vars.length}` : "";
  $("#vars-table tbody").replaceChildren(...vars.map((v) => {
    const q = v.q || {};
    const tr = el("tr", { class: "click", title: ["List the series of this variable", v.note].filter(Boolean).join("\n") },
      el("td", { class: "id" }, v.variable),
      el("td", {}, v.long_name || "—", el("span", { class: "d" }, [v.quantity, v.setting, v.outdoor === "yes" ? "outdoor" : v.outdoor === "no" ? "indoor" : "", v.kind].filter(Boolean).join(" · "))),
      el("td", {}, v.unit || "—"), el("td", { class: "nowrap num" }, rangeText(v)),
      el("td", { class: "num" }, fmtInt(v.series)), el("td", { class: "num" }, fmtRows(v.rows)), outCell(v.n_out, v.rows),
      el("td", { class: "num" + (v.min_bad ? " bad" : "") }, fmtNum(v.min)), el("td", { class: "num" }, fmtNum(q.p1)), el("td", { class: "num" }, fmtNum(q.p50)),
      el("td", { class: "num" }, fmtNum(v.mean)), el("td", { class: "num" }, fmtNum(q.p99)), el("td", { class: "num" + (v.max_bad ? " bad" : "") }, fmtNum(v.max)),
      el("td", {}, v.hist ? spark(v) : "—"));
    tr.addEventListener("click", () => {
      listVariable(v.variable);
    });
    return tr;
  }));
}

function spark(v) {
  const { counts, edges, under, over } = v.hist;
  const W = 168, H = 30, n = counts.length, bw = W / n, max = Math.max(1, ...counts);
  const svg = sv("svg", { class: "spark", width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img",
                          "aria-label": `Distribution of ${v.variable} between ${fmtNum(edges[0])} and ${fmtNum(edges[n])}` });
  counts.forEach((c, i) => {
    const h = c ? Math.max(1.5, c / max * (H - 2)) : 0;
    const r = sv("rect", { class: "bar", x: i * bw + 0.5, y: H - h, width: Math.max(1, bw - 1), height: h, rx: 1 });
    const hit = sv("rect", { class: "hit", x: i * bw, y: 0, width: bw, height: H });
    const g = sv("g"); g.append(r, hit);
    hover(g, () => [`${fmtNum(edges[i])} – ${fmtNum(edges[i + 1])} ${v.unit || ""}`,
                    [`${fmtInt(c)} of ${fmtInt(v.sample)} sampled readings`, i === 0 && under ? `${fmtInt(under)} below p1` : "",
                     i === n - 1 && over ? `${fmtInt(over)} above p99` : ""]]);
    svg.append(g);
  });
  return svg;
}

// ---- provenance (PROVENANCE of the source module + retrieval records, D-021)
function licenceCell(p) {
  if (!p) return el("td", { class: "muted" }, "—");
  return el("td", { class: "lic" }, p.publisher || "—", el("span", { class: "d" }, p.licence || "—"),
    p.watch ? el("span", { class: "pill warn", title: "Open this source to read the conditions" }, p.watch === 1 ? "1 condition to settle" : `${p.watch} conditions to settle`) : null);
}
function linkify(text) {   // text with its http(s) addresses as links
  const out = [], s = String(text ?? "");
  let at = 0;
  for (const m of s.matchAll(/https?:\/\/[^\s,;)'"<>]+/g)) {
    const url = m[0].replace(/\.+$/, "");
    if (s[m.index + m[0].length] === "<") continue;   // template such as …/<id>
    out.push(s.slice(at, m.index), el("a", { href: url, target: "_blank", rel: "noopener" }, url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")));
    at = m.index + url.length;
  }
  return [...out, s.slice(at)];
}
const fmtTime = (iso) => (iso ? `${iso.slice(0, 10)} ${iso.slice(11, 16)}` : "—");
const BASIS = {
  "recorded": "Every file was recorded while it was downloaded: request, time, checksum and code version.",
  "reconstructed": "Files predate the download records: times are the files' own, with checksums.",
  "reconstructed + recorded": "Older files: times are the files' own, with checksums. Newer files: request, time, checksum and code version were recorded during download.",
  "none": "No files recorded yet.",
};
function renderProvenance(p) {
  $("#prov-watch").replaceChildren(); $("#prov-sets").hidden = true;
  $("#prov-checked").textContent = p?.checked ? `links and licence checked ${p.checked}` : "";
  if (!p) { $("#prov-list").replaceChildren(el("dd", { class: "muted" }, "No provenance is registered for this source.")); return; }
  if (p.watch?.length) $("#prov-watch").replaceChildren(el("div", { class: "watch" }, el("b", {}, "Settle before redistributing or commercial use"),
    el("ul", {}, ...p.watch.map((w) => el("li", {}, ...linkify(w))))));
  const r = p.retrieval, rows = [];
  const add = (k, ...v) => rows.push(el("dt", {}, k), el("dd", {}, ...v));
  const list = (xs, fn) => (xs.length > 8
    ? el("details", {}, el("summary", {}, `${xs.length} entries`), el("ul", {}, ...xs.map(fn))) : el("ul", {}, ...xs.map(fn)));
  add("Publisher", p.publisher);
  add("Web page", ...linkify(p.landing));
  if (p.docs) add("Documentation", ...linkify(p.docs));
  add("Licence", p.licence, p.licence_url && p.licence_url !== p.landing ? el("span", { class: "d" }, "Stated at: ", ...linkify(p.licence_url)) : null);
  add("Attribution", ...linkify(p.attribution));
  if (p.citations?.length) add("Cite", list(p.citations, (c) => el("li", {}, ...linkify(c))));
  if (p.products?.length) add("Products", list(p.products, (x) => el("li", {}, el("code", {}, x.name), " ", ...linkify(x.citation || ""), x.licence ? el("span", { class: "d" }, "Licence: ", ...linkify(x.licence)) : null)));
  if (p.endpoints?.length) add("Downloaded from", list(p.endpoints, (e) => el("li", {}, el("code", {}, e))));
  add("Retrieved", r.first ? `${fmtTime(r.first)} → ${fmtTime(r.last)} UTC, ${fmtInt(r.files)} files` : "—",
    el("span", { class: "d" }, BASIS[r.basis] || r.basis, r.commits.length ? ` Code: ${r.commits.join(", ")}.` : ""));
  if (p.notes) add("Notes", ...linkify(p.notes));
  if (p.links?.failed.length) add("Link check", `${p.links.failed.length} of ${p.links.n} links did not answer on ${p.links.checked_at.slice(0, 10)}`,
    el("ul", {}, ...p.links.failed.map((u) => el("li", {}, ...linkify(u)))));
  $("#prov-list").replaceChildren(...rows);
  if (p.datasets?.length) {
    $("#prov-sets").hidden = false;
    $("#prov-sets-n").textContent = p.datasets.length;
    $("#prov-sets tbody").replaceChildren(...p.datasets.map((x) => el("tr", {},
      el("td", {}, x.url ? el("a", { href: x.url, target: "_blank", rel: "noopener" }, x.key) : x.key, el("span", { class: "d" }, ...linkify(x.citation))),
      el("td", { class: "small" }, [x.version, x.published].filter(Boolean).join(", ") || "—", x.newer ? el("span", { class: "pill warn" }, "newer version exists") : null),
      el("td", { class: "small" }, x.licence || "—"),
      el("td", { class: "small nowrap" }, fmtDate(x.retrieved), el("span", { class: "d" }, `${x.present} of ${x.files} files`)),
      el("td", { class: "small" + (x.md5_bad ? " bad" : "") }, x.md5_bad ? `${x.md5_bad} differ` : x.md5_ok ? `${x.md5_ok} of ${x.present} match` : "none published"))));
  }
}

// ---- metadata & access
function renderMeta(d) {
  $("#meta-n").textContent = `${d.fields.length} fields over ${fmtInt(d.n_meta)} series`;
  $("#meta-table tbody").replaceChildren(...d.fields.map((f) => el("tr", {},
    el("td", { class: "id" }, f.field), el("td", { class: "num" }, meter(f.fill)), el("td", { class: "num" }, fmtInt(f.distinct)),
    el("td", {}, ...f.top.map(([val, c]) => el("span", { class: "pill", title: val }, val, el("em", {}, fmtInt(c))))))));
  if (!d.fields.length) $("#meta-table tbody").replaceChildren(el("tr", {}, el("td", { colspan: 4, class: "muted" }, "This source has no series.jsonl metadata.")));
}

function renderAccess(d) {
  const cmds = d.commands.length ? d.commands : [{ command: `python -m soca_fm.ingest ${d.source} --help`, profile: null }];
  $("#acc-cmds").replaceChildren(...cmds.map((c) => el("div", { class: "cmd" }, el("code", {}, c.command),
    c.profile ? el("span", {}, `bulk profile “${c.profile}”, lane “${c.lane}”`) : el("span", {}, "not part of a bulk profile; see the options"))));
  $("#acc-path").textContent = `Files: ${d.path} on sentinel (D:\\Users\\Klemen\\soca-fm\\${d.path.replaceAll("/", "\\")}). Credentials: ${d.auth || "none"}.`;
  $("#acc-doc").textContent = d.doc || "No module documentation.";
}

// ---- series explorer
let serReq = 0;
async function loadSeries() {
  const name = S.src, my = ++serReq, s = S.ser;
  const qs = new URLSearchParams({ source: name, q: s.q, variable: s.variable, sort: s.sort, desc: s.desc ? "1" : "0", offset: s.offset, limit: s.limit });
  $("#ser-csv").href = `/api/catalogue/series?${new URLSearchParams({ source: name, q: s.q, variable: s.variable, format: "csv" })}`;
  let r;
  try { r = await getJSON(`/api/catalogue/series?${qs}`); }
  catch (e) { $("#ser-table tbody").replaceChildren(el("tr", {}, el("td", { colspan: 12, class: "muted" }, `Could not load series (${e.message}).`))); return; }
  if (my !== serReq || name !== S.src) return;
  S.rows = r.rows;
  $("#ser-n").textContent = `${fmtInt(r.total)}${s.q || s.variable ? " matching" : ""}`;
  $("#pg-info").textContent = r.total ? `${fmtInt(r.offset + 1)}–${fmtInt(Math.min(r.total, r.offset + r.rows.length))} of ${fmtInt(r.total)}` : "no series";
  $("#pg-prev").disabled = r.offset === 0;
  $("#pg-next").disabled = r.offset + r.rows.length >= r.total;
  markSorted($("#ser-table"), s.sort, s.desc);
  $("#ser-table tbody").replaceChildren(...r.rows.map((x) => {
    const tr = el("tr", { class: "click" + (S.sel?.series_id === x.series_id ? " sel" : "") },
      el("td", { class: "id" }, x.series_id), el("td", {}, x.name || "—"),
      el("td", { title: [x.quantity, x.setting, x.kind, `plausible ${rangeText(x)} ${x.unit || ""}`].filter(Boolean).join(" · ") },
         x.long_name || x.variable || "—", x.long_name && x.variable && x.long_name !== x.variable ? el("span", { class: "d" }, x.variable) : ""),
      el("td", { class: "nowrap" }, x.freq || "—"), el("td", { class: "num" }, fmtInt(x.n)),
      el("td", { class: "date" }, fmtDate(x.first)), el("td", { class: "date" }, fmtDate(x.last)),
      el("td", { class: "num" }, x.completeness == null ? "—" : pct(x.completeness)), outCell(x.n_out, x.n),
      el("td", { class: "num" + (x.valid_min != null && x.min < x.valid_min ? " bad" : "") }, fmtNum(x.min)), el("td", { class: "num" }, fmtNum(x.mean)),
      el("td", { class: "num" + (x.valid_max != null && x.max > x.valid_max ? " bad" : "") }, fmtNum(x.max)));
    tr.addEventListener("click", () => (location.hash = `source=${encodeURIComponent(S.src)}&series=${encodeURIComponent(x.series_id)}`));
    return tr;
  }));
}

async function selectSeries(sid) {
  let row = S.rows.find((r) => r.series_id === sid);
  if (!row) {   // linked from the quality lists: fetch its row
    try {
      const r = await getJSON(`/api/catalogue/series?${new URLSearchParams({ source: S.src, q: sid, limit: 20 })}`);
      row = r.rows.find((x) => x.series_id === sid);
    } catch (e) { /* shown below */ }
  }
  S.sel = row || { series_id: sid };
  document.querySelectorAll("#ser-table tbody tr").forEach((tr) => tr.classList.toggle("sel", tr.firstChild.textContent === sid));
  showSeries($("#ser-panel"), S.sel, { key: "series", isCurrent: () => S.sel?.series_id === sid,
    onClose: () => { $("#ser-panel").hidden = true; S.sel = null; history.replaceState(null, "", `#source=${encodeURIComponent(S.src)}`); } });
}

// details and chart of one series; o: { key (chart slot), isCurrent, onClose, link }
async function showSeries(panel, x, o) {
  const sid = x.series_id;
  panel.hidden = false;
  const ranges = el("span", { class: "links" }, ...[["30 d", 30], ["1 y", 365], ["10 y", 3650], ["All", 0]].map(([l, d]) => {
    const b = el("button", { type: "button", class: S.range === d ? "on" : null }, l);
    b.addEventListener("click", () => { S.range = d; showSeries(panel, x, o); });
    return b;
  }));
  const close = el("button", { type: "button", "aria-label": "Close" }, "×");
  close.addEventListener("click", o.onClose);
  panel.replaceChildren(
    el("div", { class: "top-row" },
      el("div", {}, el("h3", {}, [x.name, x.long_name].filter(Boolean).join(" — ") || x.variable || sid), el("div", { class: "sid" }, sid)),
      el("div", { class: "links" }, ranges, o.link,
        x.site ? el("a", { class: "btnlink", href: `/sensors/#site=${encodeURIComponent(x.site)}&s=${encodeURIComponent(sid)}` }, "Open on map") : null,
        el("a", { class: "btnlink", href: `/api/sensors/series?id=${encodeURIComponent(sid)}&max=5000`, target: "_blank" }, "JSON"), close)),
    el("div", { class: "kv" }, ...[
      ["Variable", `${x.variable || "—"}${x.unit ? ` (${x.unit})` : ""}`], ["Meaning", x.long_name || "—"], ["Quantity", x.quantity || "—"],
      ["Setting", [x.setting, x.outdoor === "yes" ? "outdoor" : x.outdoor === "no" ? "indoor" : ""].filter(Boolean).join(" · ") || "—"],
      ["Data", x.kind || "—"], ["Plausible range", `${rangeText(x)}${x.unit && rangeText(x) !== "—" ? " " + x.unit : ""}`],
      ["Outside range", x.n_out == null ? "—" : `${fmtInt(x.n_out)}${x.n && x.n_out ? ` (${pct(x.n_out / x.n)}), hidden in charts` : ""}`],
      ["Step", x.freq || "—"], ["Readings", fmtInt(x.n)],
      ["First", fmtDate(x.first)], ["Last", fmtDate(x.last)], ["Completeness", x.completeness == null ? "—" : pct(x.completeness)],
      ["Longest gap", fmtDur(x.max_gap_s)], ["Missing", fmtInt(x.n_missing)], ["Min", fmtNum(x.min)], ["Mean", fmtNum(x.mean)],
      ["Max", fmtNum(x.max)], ["Std", fmtNum(x.std)],
      ...(x.lat != null ? [["Location", `${x.lat.toFixed(4)}, ${x.lon.toFixed(4)}`]] : []),
    ].map(([k, v]) => el("div", {}, el("span", {}, k), el("b", {}, v)))),
    el("div", { class: "tchart" }, el("p", { class: "empty" }, "Loading readings…")));
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  const qs = new URLSearchParams({ id: sid, max: String(Math.min(4000, Math.max(600, panel.clientWidth * 2))) });
  if (S.range && x.last) qs.set("start", new Date(Date.parse(x.last) - S.range * 864e5).toISOString().slice(0, 19));
  let d;
  try { d = await getJSON(`/api/sensors/series?${qs}`); }
  catch (e) { if (o.isCurrent()) panel.querySelector(".tchart").replaceChildren(el("p", { class: "empty" }, `No chart for this series (${e.message}).`)); return; }
  if (!o.isCurrent()) return;   // another series was opened meanwhile
  drawSeriesChart(panel.querySelector(".tchart"), o.key, d, x);
}

function drawSeriesChart(box, key, d, meta) {
  if (S.charts[key]) { S.charts[key].destroy(); S.charts[key] = null; }
  box.textContent = "";
  if (!d.t?.length) { box.append(el("p", { class: "empty" }, "No readings in this range.")); return; }
  const axis = { stroke: cssVar("--muted"), grid: { stroke: cssVar("--grid") }, ticks: { stroke: cssVar("--grid") }, font: "11px JetBrains Mono, monospace" };
  const unit = meta.unit || "", ths = d.series?.thresholds || [];
  const series = [{}, { label: meta.long_name || meta.variable || "value", stroke: cssVar("--seq"), width: 2, points: { show: d.t.length < 120 },
                        value: (u, v) => (v == null ? "—" : `${fmtNum(v)} ${unit}`) }];
  // break the line where readings are missing: a gap > 5× the median spacing gets a null point
  const dts = d.t.slice(1).map((t, i) => t - d.t[i]).sort((a, b) => a - b);
  const medDt = dts.length ? dts[Math.floor(dts.length / 2)] : 0;
  const cols = [d.t, d.v, d.lo, d.hi].map((c) => (c ? [] : null));
  d.t.forEach((t, i) => {
    if (i && medDt && t - d.t[i - 1] > 5 * medDt) cols.forEach((c, k) => c && c.push(k === 0 ? d.t[i - 1] + medDt : null));
    cols.forEach((c, k) => c && c.push([d.t, d.v, d.lo, d.hi][k][i]));
  });
  const data = [cols[0], cols[1]];
  let bands;
  if (d.aggregated) {
    series.push({ label: "min", stroke: "transparent", value: (u, v) => fmtNum(v) }, { label: "max", stroke: "transparent", value: (u, v) => fmtNum(v) });
    data.push(cols[2], cols[3]);
    bands = [{ series: [3, 2], fill: cssVar("--seq-soft") }];
  }
  S.charts[key] = new uPlot({ width: box.clientWidth, height: 260, series, bands, cursor: { drag: { x: true, y: false } },
    axes: [{ ...axis }, { ...axis, size: 64, values: (u, vals) => vals.map(fmtNum) }], scales: { x: { time: true }, ...(ths.length ? { y: { range: SocaThresholds.range(ths) } } : {}) }, legend: { live: true },
    plugins: [SocaThresholds.plugin(ths, unit)] }, data, box);
  const note = SocaThresholds.note(ths, unit); if (note) box.append(note);
  if (d.aggregated) box.append(el("p", { class: "muted small" }, `${fmtInt(d.n)} readings shown as ${fmtDur(d.bucket_s)} means with a min–max band.`));
}

$("#ser-table thead").addEventListener("click", (e) => {
  const k = e.target.closest("th")?.dataset.k; if (!k) return;
  S.ser.desc = S.ser.sort === k ? !S.ser.desc : ["n", "completeness", "min", "mean", "max", "last"].includes(k);
  S.ser.sort = k; S.ser.offset = 0; loadSeries();
});
let qTimer;
$("#ser-q").addEventListener("input", () => { clearTimeout(qTimer); qTimer = setTimeout(() => { S.ser.q = $("#ser-q").value.trim(); S.ser.offset = 0; loadSeries(); }, 250); });
$("#ser-var").addEventListener("change", () => { S.ser.variable = $("#ser-var").value; S.ser.offset = 0; loadSeries(); });
$("#pg-prev").addEventListener("click", () => { S.ser.offset = Math.max(0, S.ser.offset - S.ser.limit); loadSeries(); });
$("#pg-next").addEventListener("click", () => { S.ser.offset += S.ser.limit; loadSeries(); });
$(".back").addEventListener("click", (e) => { e.preventDefault(); location.hash = browseHash(); });
document.querySelectorAll(".subnav a").forEach((a) => a.addEventListener("click", (e) => {
  e.preventDefault(); $("#" + a.dataset.sec).scrollIntoView({ behavior: "smooth" });
}));

// ------------------------------------------------------------------ boot, theme, refresh
$("#theme").addEventListener("click", () => {
  const next = theme() === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("soca-theme", next);
  if (S.all && !$("#view-all").hidden) { renderAll(); drawBrowse(); if (B.open) openBrowseSeries(B.open); }
  if (S.detail && !$("#view-src").hidden) { renderSource(); if (S.sel) selectSeries(S.sel.series_id); }
});
let resizeT;
addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => {
  if (S.all && !$("#view-all").hidden) drawGraph();
  if (S.detail && !$("#view-src").hidden) { drawCoverage(S.detail.coverage); renderProfile(S.detail.profile); }
}, 200); });

async function loadAll() {
  try {
    S.all = await getJSON("/api/catalogue/sources");
    $("#updated").textContent = S.all.scanned ? `scanned ${S.all.scanned.slice(11, 16)}` : "no scan yet";
    if (!$("#view-all").hidden) renderAll();
  } catch (e) { $("#updated").textContent = "offline"; }
}
loadAll().then(route);
setInterval(loadAll, 5 * 60 * 1000);
