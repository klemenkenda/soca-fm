"use strict";
// SOČA·FM data catalogue: all sources (coverage + table) → one source (profile, variables, series, metadata, access).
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
  else showAll();
}
addEventListener("hashchange", route);

// ------------------------------------------------------------------ all sources
function showAll() {
  $("#view-src").hidden = true; $("#view-all").hidden = false;
  S.src = null;
  document.title = "SOČA·FM — data catalogue";
  if (S.all) renderAll();
}

function renderAll() {
  const { sources, totals } = S.all;
  const withData = sources.filter((s) => s.rows);
  const firsts = withData.map((s) => s.first).filter(Boolean).sort();
  const profiled = sources.filter((s) => s.profile).length;
  const tiles = [
    ["Sources", fmtInt(sources.length), `${withData.length} with data`],
    ["Time series", fmtShort(totals.series), "distinct series"],
    ["Rows", fmtShort(totals.rows), "observations stored"],
    ["On disk", fmtBytes(totals.size_bytes), `${fmtInt(totals.files)} files`],
    ["Earliest data", firsts[0] ? firsts[0].slice(0, 4) : "—", firsts[0] ? `from ${firsts[0]}` : ""],
    ["Profiled", `${profiled}/${withData.length}`, "sources with analysis"],
  ];
  $("#tiles-all").replaceChildren(...tiles.map(([k, v, s]) => el("div", { class: "tile" }, el("p", { class: "k" }, k), el("p", { class: "v" }, v), el("p", { class: "s" }, s))));
  drawCoverage(withData);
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

function drawCoverage(list) {
  const box = $("#coverage");
  const rows = list.filter((s) => s.first && s.last).sort((a, b) =>
    CAT_ORDER.indexOf(a.category) - CAT_ORDER.indexOf(b.category) || a.first.localeCompare(b.first) || a.source.localeCompare(b.source));
  if (!rows.length) { box.replaceChildren(el("p", { class: "empty" }, "No data scanned yet.")); return; }
  const t = (d) => Date.parse(d + "T00:00:00Z");
  const t0 = Math.min(...rows.map((s) => t(s.first))), t1 = Math.max(Date.now(), ...rows.map((s) => t(s.last)));
  const W = Math.max(640, box.clientWidth), L = 150, R = 16, RH = 22, top = 8, H = top + rows.length * RH + 26;
  const x = (ms) => L + (ms - t0) / (t1 - t0) * (W - L - R);
  const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": "Coverage of each source over time" });
  const y0 = new Date(t0).getUTCFullYear(), y1 = new Date(t1).getUTCFullYear();
  const span = y1 - y0, step = span > 60 ? 10 : span > 25 ? 5 : span > 10 ? 2 : 1;
  for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step) {
    const xx = x(Date.UTC(y, 0, 1));
    svg.append(sv("line", { x1: xx, x2: xx, y1: top - 4, y2: H - 22, class: "gridline" }));
    const tx = sv("text", { x: xx, y: H - 8, "text-anchor": "middle", class: "ax" }); tx.textContent = y; svg.append(tx);
  }
  const now = x(Date.now());
  svg.append(sv("line", { x1: now, x2: now, y1: top - 4, y2: H - 22, stroke: "var(--muted)", "stroke-dasharray": "3 3" }));
  rows.forEach((s, i) => {
    const y = top + i * RH;
    const g = sv("g", { class: "row" });
    g.append(sv("rect", { x: 0, y, width: W, height: RH, class: "hit", rx: 6 }));
    const lbl = sv("text", { x: L - 10, y: y + RH / 2 + 4, "text-anchor": "end" }); lbl.textContent = s.source; g.append(lbl);
    const a = x(t(s.first)), b = Math.max(a + 4, x(t(s.last)));
    g.append(sv("rect", { x: a, y: y + 5, width: b - a, height: RH - 10, rx: 4, fill: catColor(s.category) }));
    hover(g, () => [s.source, [s.category + (s.domain ? ` · ${s.domain}` : ""), `${s.first} → ${s.last}`,
                               `${fmtInt(s.series)} series · ${fmtShort(s.rows)} rows · ${fmtBytes(s.size_bytes)}`]]);
    g.addEventListener("click", () => (location.hash = `source=${encodeURIComponent(s.source)}`));
    svg.append(g);
  });
  box.replaceChildren(svg);
  const cats = CAT_ORDER.filter((c) => rows.some((s) => s.category === c));
  $("#cov-legend").replaceChildren(...cats.map((c) => el("span", {}, el("i", { class: "catdot", style: `background:${catColor(c)}` }), c)));
}

function drawSourceTable() {
  const q = $("#src-q").value.trim().toLowerCase(), cat = $("#src-cat").value, dom = $("#src-dom").value;
  let list = S.all.sources.filter((s) => (!cat || s.category === cat) && (!dom || s.domain === dom)
    && (!q || `${s.source} ${s.description} ${s.domain} ${semText(s)}`.toLowerCase().includes(q)));
  const { k, desc } = S.sortAll;
  const val = (s) => k === "completeness" ? s.profile?.median_completeness : k === "freq" ? s.profile?.freq : k === "kind" ? semText(s) : s[k];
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
      el("td", { class: "nowrap" }, el("i", { class: "catdot", style: `background:${catColor(s.category)}` }), s.category),
      el("td", {}, s.domain || "—"),
      el("td", { class: "small", title: (s.semantic?.settings || []).join(", ") }, semText(s) || "—"),
      el("td", { class: "num" }, fmtInt(s.series)), el("td", { class: "num" }, fmtShort(s.rows)),
      el("td", { class: "num" }, fmtBytes(s.size_bytes)),
      el("td", { class: "date" }, s.first ? `${s.first} → ${s.last}` : "—"),
      el("td", {}, s.profile?.freq || "—"),
      el("td", { class: "num" }, meter(s.profile?.median_completeness)),
      el("td", { class: "small" }, s.auth || "open"));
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
  S.sortAll = { k, desc: S.sortAll.k === k ? !S.sortAll.desc : !["source", "category", "domain", "auth", "freq", "first"].includes(k) };
  drawSourceTable();
});
["#src-q", "#src-cat", "#src-dom"].forEach((s) => $(s).addEventListener("input", drawSourceTable));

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
      el("span", { class: d.auth ? "pill warn" : "pill" }, d.auth ? `credentials: ${d.auth}` : "open access, no credentials"),
      d.module ? el("span", { class: "pill" }, `module: soca_fm.ingest.${d.module}`) : null));
  const tiles = [
    ["Series", fmtInt(d.series ?? p?.series), `${fmtInt(d.n_meta)} described in metadata`],
    ["Rows", fmtShort(d.rows ?? p?.rows), "observations"],
    ["On disk", fmtBytes(d.size_bytes), `${fmtInt(d.files)} files`],
    ["Coverage", d.first ? `${d.first.slice(0, 4)}–${d.last.slice(0, 4)}` : "—", d.first ? `${d.first} → ${d.last}` : ""],
    ["Typical step", p?.freq_counts?.[0]?.[0] || "—", p ? `${p.freq_counts.length} step types` : "no profile yet"],
    ["Completeness", p ? pct(p.median_completeness) : "—", "median over series"],
  ];
  $("#tiles-src").replaceChildren(...tiles.map(([k, v, s]) => el("div", { class: "tile" }, el("p", { class: "k" }, k), el("p", { class: "v" }, v), el("p", { class: "s" }, s))));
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
    [pct(p.missing_rows / Math.max(1, p.rows)), `missing values (${fmtShort(p.missing_rows)} rows)`],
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
      el("td", { class: "num" }, fmtInt(v.series)), el("td", { class: "num" }, fmtShort(v.rows)), outCell(v.n_out, v.rows),
      el("td", { class: "num" + (v.min_bad ? " bad" : "") }, fmtNum(v.min)), el("td", { class: "num" }, fmtNum(q.p1)), el("td", { class: "num" }, fmtNum(q.p50)),
      el("td", { class: "num" }, fmtNum(v.mean)), el("td", { class: "num" }, fmtNum(q.p99)), el("td", { class: "num" + (v.max_bad ? " bad" : "") }, fmtNum(v.max)),
      el("td", {}, v.hist ? spark(v) : "—"));
    tr.addEventListener("click", () => {
      $("#ser-var").value = v.variable; S.ser.variable = v.variable; S.ser.offset = 0; loadSeries();
      $("#sec-series").scrollIntoView({ behavior: "smooth" });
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
  const x = S.sel, panel = $("#ser-panel");
  panel.hidden = false;
  const ranges = el("span", { class: "links" }, ...[["30 d", 30], ["1 y", 365], ["10 y", 3650], ["All", 0]].map(([l, d]) => {
    const b = el("button", { type: "button", class: S.range === d ? "on" : null }, l);
    b.addEventListener("click", () => { S.range = d; selectSeries(sid); });
    return b;
  }));
  const close = el("button", { type: "button", "aria-label": "Close" }, "×");
  close.addEventListener("click", () => { panel.hidden = true; S.sel = null; history.replaceState(null, "", `#source=${encodeURIComponent(S.src)}`); });
  panel.replaceChildren(
    el("div", { class: "top-row" },
      el("div", {}, el("h3", {}, [x.name, x.long_name].filter(Boolean).join(" — ") || x.variable || sid), el("div", { class: "sid" }, sid)),
      el("div", { class: "links" }, ranges,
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
    el("div", { id: "ser-chart", class: "tchart" }, el("p", { class: "empty" }, "Loading readings…")));
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  const qs = new URLSearchParams({ id: sid, max: String(Math.min(4000, Math.max(600, panel.clientWidth * 2))) });
  if (S.range && x.last) qs.set("start", new Date(Date.parse(x.last) - S.range * 864e5).toISOString().slice(0, 19));
  let d;
  try { d = await getJSON(`/api/sensors/series?${qs}`); }
  catch (e) { $("#ser-chart").replaceChildren(el("p", { class: "empty" }, `No chart for this series (${e.message}).`)); return; }
  if (S.sel?.series_id !== sid) return;
  drawSeriesChart(d, x);
}

function drawSeriesChart(d, meta) {
  const box = $("#ser-chart");
  if (S.charts.series) { S.charts.series.destroy(); S.charts.series = null; }
  box.textContent = "";
  if (!d.t?.length) { box.append(el("p", { class: "empty" }, "No readings in this range.")); return; }
  const axis = { stroke: cssVar("--muted"), grid: { stroke: cssVar("--grid") }, ticks: { stroke: cssVar("--grid") }, font: "11px JetBrains Mono, monospace" };
  const unit = meta.unit || "";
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
  S.charts.series = new uPlot({ width: box.clientWidth, height: 260, series, bands, cursor: { drag: { x: true, y: false } },
    axes: [{ ...axis }, { ...axis, size: 64, values: (u, vals) => vals.map(fmtNum) }], scales: { x: { time: true } }, legend: { live: true } }, data, box);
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
$(".back").addEventListener("click", (e) => { e.preventDefault(); location.hash = ""; });
document.querySelectorAll(".subnav a").forEach((a) => a.addEventListener("click", (e) => {
  e.preventDefault(); $("#" + a.dataset.sec).scrollIntoView({ behavior: "smooth" });
}));

// ------------------------------------------------------------------ boot, theme, refresh
$("#theme").addEventListener("click", () => {
  const next = theme() === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("soca-theme", next);
  if (S.all && !$("#view-all").hidden) renderAll();
  if (S.detail && !$("#view-src").hidden) { renderSource(); if (S.sel) selectSeries(S.sel.series_id); }
});
let resizeT;
addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => {
  if (S.all && !$("#view-all").hidden) drawCoverage(S.all.sources.filter((s) => s.rows));
  if (S.detail && !$("#view-src").hidden) renderProfile(S.detail.profile);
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
