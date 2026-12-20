// SOČA-FM data collection dashboard. Plain JS + SVG, no external libraries.
"use strict";

const $ = (s) => document.querySelector(s);
const NS = "http://www.w3.org/2000/svg";
const PALETTES = {
  dark: ["#8b5cf6", "#22d3ee", "#34d399", "#fbbf24", "#f472b6", "#60a5fa", "#a3e635", "#fb7185",
         "#c084fc", "#2dd4bf", "#f97316", "#94a3b8"],
  light: ["#7c3aed", "#0891b2", "#059669", "#d97706", "#db2777", "#2563eb", "#65a30d", "#e11d48",
          "#9333ea", "#0d9488", "#ea580c", "#64748b"],
};
const theme = () => document.documentElement.dataset.theme === "light" ? "light" : "dark";
let PALETTE = PALETTES[theme()];
const STATUSES = {
  dark: { "Failing": "#fb7185", "Limited": "#fbbf24", "Live": "#8b5cf6", "Downloading": "#22d3ee", "Updated": "#34d399", "Idle": "#64748b", "Empty": "#fb7185" },
  light: { "Failing": "#e11d48", "Limited": "#d97706", "Live": "#7c3aed", "Downloading": "#0891b2", "Updated": "#059669", "Idle": "#94a3b8", "Empty": "#e11d48" },
};
let STATUS = STATUSES[theme()];
let state = null, sortKey = "rows", sortAsc = false, domainColor = {};

// ------------------------------------------------------------------ formatting
const fmtInt = (n) => (n == null ? "—" : Math.round(n).toLocaleString("en-US"));
function fmtShort(n) {
  if (n == null) return "—";
  const a = Math.abs(n);
  if (a >= 1e9) return (n / 1e9).toFixed(a >= 1e10 ? 0 : 1) + " B";
  if (a >= 1e6) return (n / 1e6).toFixed(a >= 1e7 ? 0 : 1) + " M";
  if (a >= 1e3) return (n / 1e3).toFixed(a >= 1e4 ? 0 : 1) + " k";
  return String(Math.round(n));
}
// row counts: three decimals, so growth between scans is visible
function fmtRows(n) {
  if (n == null) return "—";
  const [d, u] = n >= 1e9 ? [1e9, " B"] : n >= 1e6 ? [1e6, " M"] : n >= 1e3 ? [1e3, " k"] : [1, ""];
  return d === 1 ? String(Math.round(n)) : (n / d).toFixed(3) + u;
}
function fmtBytes(b) {
  if (b == null) return "—";
  const u = ["B", "kB", "MB", "GB", "TB"];
  let i = 0;
  while (b >= 1000 && i < u.length - 1) { b /= 1000; i++; }
  return (b >= 100 || i === 0 ? b.toFixed(0) : b.toFixed(1)) + " " + u[i];
}
function ago(iso) {
  if (!iso) return "—";
  const m = (Date.now() - new Date(iso).getTime()) / 60000;
  if (m < 1) return "just now";
  if (m < 60) return Math.round(m) + " min ago";
  if (m < 48 * 60) return Math.round(m / 60) + " h ago";
  return Math.round(m / 1440) + " d ago";
}
const idle = (min) => (min < 60 ? Math.round(min) + " min" : min < 2880 ? Math.round(min / 60) + " h" : Math.round(min / 1440) + " d");
function el(tag, attrs = {}, text) {
  const e = tag.startsWith("svg:") ? document.createElementNS(NS, tag.slice(4)) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}

// ------------------------------------------------------------------ tooltip
const tip = $("#tip");
function showTip(ev, title, lines) {
  tip.replaceChildren(el("b", {}, title), ...lines.map((l) => el("span", {}, l)));
  tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
  if (y + h > innerHeight - 8) y = ev.clientY - h - 14;
  tip.style.left = x + "px"; tip.style.top = y + "px";
}
const hideTip = () => (tip.hidden = true);

// ------------------------------------------------------------------ status per source
function enrich(s) {
  const procs = s.live.processes.filter((p) => p.kind === "download");
  const pollers = s.live.pollers || {};
  const srcs = (s.inventory?.sources || []).map((r) => {
    const running = procs.filter((p) => p.source === r.source ||
      (r.source === "traffic" && p.command.startsWith("traffic")));
    const fresh = r.last_write && (Date.now() - new Date(r.last_write).getTime()) < 864e5;
    let status = "Idle";
    const waiting = running.length > 0 && running.every((p) => p.wait);   // alive, but queued or asleep
    if (!r.rows) status = waiting ? "Waiting" : running.length ? "Downloading" : "Empty";
    else if (s.progress?.limits?.[r.source])
      status = ["server", "auth"].includes(s.progress.limits[r.source].kind) ? "Failing" : "Limited";
    else if (running.length && pollers[r.source]) status = "Live";
    else if (waiting) status = "Waiting";
    else if (running.length) status = "Downloading";
    else if (fresh) status = "Updated";
    return { ...r, status, running };
  });
  const domains = [...new Set(srcs.map((r) => r.domain || "other"))].sort();
  domainColor = Object.fromEntries(domains.map((d, i) => [d, PALETTE[i % PALETTE.length]]));
  return srcs;
}

// ------------------------------------------------------------------ charts
function measure(svg, labels) {
  const t = el("svg:text", { class: "lbl" });
  svg.appendChild(t);
  let w = 0;
  for (const l of labels) { t.textContent = l; w = Math.max(w, t.getComputedTextLength()); }
  t.remove();
  return w;
}

function hbar(container, rows, { value, label, color, log = false, fmt = fmtShort, tipLines }) {
  container.replaceChildren();
  if (!rows.length) return container.appendChild(el("p", { class: "empty" }, "No data yet."));
  const W = container.clientWidth || 500, bh = 18, gap = 7;
  const svg = el("svg:svg", { role: "img" });
  container.appendChild(svg);
  const lw = Math.min(measure(svg, rows.map(label)) + 10, W * 0.4);
  const m = { l: lw, r: 72, t: 4, b: 22 };
  const H = m.t + m.b + rows.length * (bh + gap);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("height", H);
  const vmax = Math.max(...rows.map(value));
  const lo = log ? Math.max(1, Math.pow(10, Math.floor(Math.log10(Math.max(1, Math.min(...rows.map(value).filter((v) => v > 0))))))) : 0;
  const x = (v) => {
    if (log) return m.l + (Math.log10(Math.max(v, lo)) - Math.log10(lo)) / (Math.log10(vmax * 1.2) - Math.log10(lo)) * (W - m.l - m.r);
    return m.l + v / (vmax * 1.05) * (W - m.l - m.r);
  };
  // grid
  const ticks = [];
  if (log) for (let p = Math.log10(lo); p <= Math.log10(vmax * 1.2); p++) ticks.push(Math.pow(10, p));
  else for (let i = 0; i <= 4; i++) ticks.push(vmax * 1.05 * i / 4);
  for (const tv of ticks) {
    const xx = x(tv);
    svg.appendChild(el("svg:line", { x1: xx, x2: xx, y1: m.t, y2: H - m.b, class: "gridline" }));
    svg.appendChild(el("svg:text", { x: xx, y: H - 6, "text-anchor": "middle" }, fmtShort(tv)));
  }
  rows.forEach((r, i) => {
    const y = m.t + i * (bh + gap), v = value(r);
    svg.appendChild(el("svg:text", { x: m.l - 6, y: y + bh / 2, "text-anchor": "end", "dominant-baseline": "central", class: "lbl" }, label(r)));
    const rect = el("svg:rect", { x: m.l, y, height: bh, rx: 4, width: Math.max(2, x(v) - m.l), class: "mark" });
    rect.style.fill = color(r); rect.style.color = color(r); rect.style.fillOpacity = 0.9;
    rect.addEventListener("pointermove", (ev) => showTip(ev, label(r), tipLines(r)));
    rect.addEventListener("pointerleave", hideTip);
    svg.appendChild(rect);
    svg.appendChild(el("svg:text", { x: x(v) + 6, y: y + bh / 2, "dominant-baseline": "central", class: "val" }, fmt(v)));
  });
  svg.setAttribute("aria-label", "Horizontal bar chart");
}

function coverage(container, rows) {
  container.replaceChildren();
  const d = rows.filter((r) => r.first && r.last).map((r) => ({ ...r, a: new Date(r.first), b: new Date(r.last) }))
    .sort((u, v) => u.a - v.a);
  if (!d.length) return container.appendChild(el("p", { class: "empty" }, "No data yet."));
  const W = container.clientWidth || 500, bh = 18, gap = 7;
  const svg = el("svg:svg", { role: "img", "aria-label": "Time coverage per source" });
  container.appendChild(svg);
  const lw = Math.min(measure(svg, d.map((r) => r.source)) + 10, W * 0.4);
  const m = { l: lw, r: 12, t: 4, b: 22 };
  const H = m.t + m.b + d.length * (bh + gap);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("height", H);
  const t0 = Math.min(...d.map((r) => +r.a)), t1 = Math.max(...d.map((r) => +r.b), Date.now());
  const x = (t) => m.l + (t - t0) / (t1 - t0) * (W - m.l - m.r);
  const y0 = new Date(t0).getUTCFullYear(), y1 = new Date(t1).getUTCFullYear();
  const step = Math.max(1, Math.ceil((y1 - y0) / Math.max(2, Math.floor((W - m.l) / 60))));
  for (let yr = Math.ceil(y0 / step) * step; yr <= y1; yr += step) {
    const xx = x(Date.UTC(yr, 0, 1));
    svg.appendChild(el("svg:line", { x1: xx, x2: xx, y1: m.t, y2: H - m.b, class: "gridline" }));
    svg.appendChild(el("svg:text", { x: xx, y: H - 6, "text-anchor": "middle" }, yr));
  }
  const now = x(Date.now());
  svg.appendChild(el("svg:line", { x1: now, x2: now, y1: m.t, y2: H - m.b, class: "axis", "stroke-dasharray": "3 3" }));
  d.forEach((r, i) => {
    const y = m.t + i * (bh + gap);
    svg.appendChild(el("svg:text", { x: m.l - 6, y: y + bh / 2, "text-anchor": "end", "dominant-baseline": "central", class: "lbl" }, r.source));
    const rect = el("svg:rect", { x: x(+r.a), y, height: bh, rx: 4, width: Math.max(3, x(+r.b) - x(+r.a)), class: "mark" });
    rect.style.fill = domainColor[r.domain || "other"]; rect.style.color = domainColor[r.domain || "other"];
    rect.style.fillOpacity = 0.9;
    rect.addEventListener("pointermove", (ev) => showTip(ev, r.source, [`${r.first} → ${r.last}`, `${fmtInt(r.series)} series · ${fmtRows(r.rows)} rows`]));
    rect.addEventListener("pointerleave", hideTip);
    svg.appendChild(rect);
  });
}

function growth(container, hist) {
  container.replaceChildren();
  const pts = hist.map((h) => ({ t: new Date(h.t), v: h.rows })).filter((p) => !isNaN(p.t));
  if (pts.length < 2) {
    return container.appendChild(el("p", { class: "empty" },
      pts.length ? `One scan so far (${fmtRows(pts[0].v)} rows). The line appears after the next scan.` : "No scans yet."));
  }
  const W = container.clientWidth || 500, H = 220, m = { l: 52, r: 12, t: 10, b: 24 };
  const svg = el("svg:svg", { role: "img", "aria-label": "Total rows over time", viewBox: `0 0 ${W} ${H}`, height: H });
  container.appendChild(svg);
  const t0 = +pts[0].t, t1 = +pts[pts.length - 1].t;
  const vmin = Math.min(...pts.map((p) => p.v)) * 0.98, vmax = Math.max(...pts.map((p) => p.v)) * 1.02;
  const x = (t) => m.l + (t - t0) / Math.max(1, t1 - t0) * (W - m.l - m.r);
  const y = (v) => H - m.b - (v - vmin) / Math.max(1, vmax - vmin) * (H - m.t - m.b);
  for (let i = 0; i <= 4; i++) {
    const v = vmin + (vmax - vmin) * i / 4;
    svg.appendChild(el("svg:line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), class: "gridline" }));
    svg.appendChild(el("svg:text", { x: m.l - 6, y: y(v), "text-anchor": "end", "dominant-baseline": "central" }, fmtShort(v)));
  }
  const fmtT = (t) => new Date(t).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  [t0, t1].forEach((t, i) => svg.appendChild(el("svg:text", { x: x(t), y: H - 6, "text-anchor": i ? "end" : "start" }, fmtT(t))));
  const defs = el("svg:defs");
  const [ca, cb] = PALETTE;
  defs.innerHTML = `<linearGradient id="gArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${ca}" stop-opacity=".4"/>` +
    `<stop offset="1" stop-color="${cb}" stop-opacity="0"/></linearGradient>` +
    `<linearGradient id="gLine" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${ca}"/><stop offset="1" stop-color="${cb}"/></linearGradient>`;
  svg.appendChild(defs);
  const line = pts.map((p, i) => (i ? "L" : "M") + x(+p.t) + "," + y(p.v)).join(" ");
  svg.appendChild(el("svg:path", { d: `${line} L${x(t1)},${H - m.b} L${x(t0)},${H - m.b} Z`, fill: "url(#gArea)" }));
  svg.appendChild(el("svg:path", { d: line, fill: "none", stroke: "url(#gLine)", "stroke-width": 2.5,
                                     "stroke-linejoin": "round", "stroke-linecap": "round" }));
  pts.forEach((p) => {
    const c = el("svg:circle", { cx: x(+p.t), cy: y(p.v), r: 3.5, "stroke-width": 1.5 });
    c.style.fill = PALETTE[1]; c.style.stroke = "var(--bg)";
    c.addEventListener("pointermove", (ev) => showTip(ev, fmtT(+p.t), [fmtInt(p.v) + " rows"]));
    c.addEventListener("pointerleave", hideTip);
    svg.appendChild(c);
  });
}

// ------------------------------------------------------------------ tables
function pill(text, color) {
  const s = el("span", { class: "pill" });
  const sw = el("span", { class: "sw" }); sw.style.background = color; sw.style.color = color;
  s.append(sw, el("span", {}, text));
  return s;
}

function sourcesTable(srcs) {
  const tb = $("#tbl-sources tbody");
  tb.replaceChildren();
  const rows = srcs.slice().sort((a, b) => {
    const va = a[sortKey] ?? "", vb = b[sortKey] ?? "";
    const c = typeof va === "number" && typeof vb === "number" ? va - vb : String(va).localeCompare(String(vb));
    return sortAsc ? c : -c;
  });
  for (const r of rows) {
    const tr = tb.insertRow();
    const td = (v, cls) => { const c = tr.insertCell(); if (cls) c.className = cls; c.textContent = v; return c; };
    td(r.source);
    tr.insertCell().appendChild(pill(r.domain || "—", domainColor[r.domain || "other"]));
    tr.insertCell().appendChild(pill(r.status, STATUS[r.status] || STATUS.Idle));
    td(fmtInt(r.series), "num");
    const rc = td(fmtInt(r.rows), "num");
    if (r.staged_rows) {
      const n = el("small", { class: "staged", title: "Poller snapshots waiting for the daily merge (after midnight UTC); repeated observations are de-duplicated then" },
                   `incl. ${fmtRows(r.staged_rows)} staged`);
      rc.append(n);
    } td(r.first || "—", "date"); td(r.last || "—", "date");
    td(fmtBytes(r.size_bytes), "num"); td(fmtInt(r.files), "num"); td(ago(r.last_write));
    td(r.description || "", "desc");
  }
  document.querySelectorAll("#tbl-sources th").forEach((th) => {
    th.classList.toggle("sorted", th.dataset.k === sortKey);
    th.classList.toggle("asc", th.dataset.k === sortKey && sortAsc);
  });
}

function procsTable(procs) {
  const tb = $("#tbl-procs tbody");
  tb.replaceChildren();
  if (!procs.length) { tb.insertRow().insertCell().textContent = "No ingest processes running."; return; }
  for (const p of procs) {
    const tr = tb.insertRow();
    tr.insertCell().textContent = p.pid;
    tr.insertCell().textContent = p.started ? p.started.replace("T", " ") : "—";
    tr.insertCell().appendChild(pill(p.wait ? p.wait.state : p.kind, p.kind === "download" && !p.wait ? STATUS.Downloading : STATUS.Idle));
    const c = tr.insertCell(); c.className = "mono"; c.textContent = p.command;
    if (p.wait) c.append(el("small", { class: "open-note" }, " " + waitText(p.wait)));
  }
}

function logsTable(logs) {
  const tb = $("#tbl-logs tbody");
  tb.replaceChildren();
  for (const l of logs) {
    const tr = tb.insertRow();
    tr.insertCell().textContent = l.log;
    const c1 = tr.insertCell(); c1.className = "num"; c1.textContent = idle(l.minutes_idle);
    const c2 = tr.insertCell(); c2.className = "num"; c2.textContent = fmtInt(l.saved_recent);
    const c3 = tr.insertCell(); c3.className = "num" + (l.errors_recent ? " err" : ""); c3.textContent = fmtInt(l.errors_recent);
    const c4 = tr.insertCell(); c4.className = "mono"; c4.textContent = l.last;
  }
}

// ------------------------------------------------------------------ render
const REM_STATES = ["limited", "running", "queued", "waiting", "incomplete", "live", "failed", "complete", "finished", "not run"];
const expanded = new Set();
const hhmm = (sec) => new Date(sec * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const waitText = (w) => (w.why || w.state) + (w.until ? ` · next try ${hhmm(w.until)}` : "");
const LIMIT_LABEL = { quota: "quota hit", rate: "rate limited", server: "server errors", auth: "auth failed" };
const REM_COLOR = () => ({ limited: theme() === "light" ? "#d97706" : "#fbbf24", running: STATUS.Downloading, live: STATUS.Live, queued: STATUS.Idle, waiting: STATUS.Idle,
  incomplete: theme() === "light" ? "#d97706" : "#fbbf24", failed: STATUS.Empty, complete: STATUS.Updated,
  finished: STATUS.Updated, "not run": STATUS.Idle });
let remFilter = "open";
const remSort = { k: null, asc: true };   // k null: default order (state, then most left)
const remLabel = (i) => i.state === "complete" ? "up to date" : i.state === "limited" ? (LIMIT_LABEL[i.limit?.kind] || "limited") : i.state;
const remLane = (i) => (i.lane ? `${i.profile}/${i.lane}` : "");
// time of day today, else with the date
const dayTime = (sec) => (new Date(sec * 1000).toDateString() === new Date().toDateString() ? "" :
  new Date(sec * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) + " ") + hhmm(sec);
const every = (min) => (min == null ? "" : min < 60 ? `every ${min} min` : min < 1440 ? `every ${min / 60} h` : min === 1440 ? "every day" : `every ${min / 1440} days`);
const remLast = (i) => (i.schedule?.last ? dayTime(i.schedule.last) : i.schedule?.running_since ? "first run" : "—");
const remEta = (i) => i.schedule ? (i.schedule.running_since ? "running now" : i.schedule.next ? dayTime(i.schedule.next) : "—") : i.state === "limited" ? (!i.pid ? "stopped" : i.limit?.resume_at ? "resumes " + hhmm(i.limit.resume_at) : "blocked")
  : i.state === "waiting" && i.wait?.until ? "next try " + hhmm(i.wait.until)
  : i.state === "running" || i.state === "queued" ? fmtEta(i.eta_hours) : "—";
const REM_VALUE = {   // what each column sorts by; null goes last in either direction
  command: (i) => i.command, lane: (i) => remLane(i) || null, state: remLabel,
  progress: (i) => { const closed = (i.total || 0) - (i.open || 0); return i.total ? (closed > 0 ? Math.min(1, i.done / closed) : 1) : null; },
  done: (i) => (i.total ? i.done : null), left: (i) => (i.total ? Math.max(0, i.total - i.done - (i.open || 0)) : null),
  rate: (i) => (i.rate_per_h != null && (i.pid || i.rate_per_h > 0) ? i.rate_per_h : null),
  last: (i) => i.schedule?.last ?? null,
  eta: (i) => {   // seconds from now
    if (i.schedule) return i.schedule.running_since ? 0 : i.schedule.next ? i.schedule.next - Date.now() / 1000 : null;
    const at = i.state === "limited" ? i.pid && i.limit?.resume_at : i.state === "waiting" ? i.wait?.until : null;
    return at ? at - Date.now() / 1000 : (i.state === "running" || i.state === "queued") && i.eta_hours != null ? i.eta_hours * 3600 : null;
  },
};
function remMatches(i) {
  const col = $("#rem-col").value, words = $("#rem-q").value.toLowerCase().split(/\s+/).filter(Boolean);
  const text = { command: i.command, lane: remLane(i), state: `${remLabel(i)} ${i.state}` };
  const hay = (col ? text[col] : [text.command, text.lane, text.state, remLast(i), remEta(i), i.error || ""].join(" ")).toLowerCase();
  return words.every((w) => hay.includes(w));
}
function remCompare(a, b) {
  const x = REM_VALUE[remSort.k](a), y = REM_VALUE[remSort.k](b);
  if (x == null || y == null) return (x == null) - (y == null);
  return (typeof x === "number" ? x - y : x.localeCompare(y, undefined, { numeric: true })) * (remSort.asc ? 1 : -1);
}
const fmtEta = (h) => (h == null ? "—" : h < 1 ? Math.max(1, Math.round(h * 60)) + " min" : h < 48 ? h.toFixed(1) + " h" : Math.round(h / 24) + " d");

function remaining(pr) {
  if (!pr) { $("#rem-cap").textContent = "Planning downloads… (first plan takes a minute after a restart)"; return; }
  const items = pr.items;
  const open = items.filter((i) => ["limited", "running", "queued", "waiting", "incomplete", "failed"].includes(i.state));
  const pct = pr.total ? (100 * pr.done / pr.total) : 0;
  $("#rem-pct").textContent = pr.total ? pct.toFixed(1) + " %" : "—";
  const left = pr.total - pr.done;
  const etas = items.filter((i) => i.state === "running" && i.eta_hours != null).map((i) => i.eta_hours);
  $("#rem-sub").textContent = `${fmtInt(left)} of ${fmtInt(pr.total)} chunks left · ${open.length} unfinished commands` +
    (etas.length ? ` · running ones done in ~${fmtEta(Math.max(...etas))}` : "");
  $("#rem-bar").style.width = pct.toFixed(1) + "%";
  $("#rem-cap").textContent = "Chunks planned by each download command vs chunks on disk · re-planned every 2 min · rate and ETA from the last 6 h (shown after 10 min of measurements) · ";
  $("#rem-cap").append(el("span", { id: "rem-when" }, "updated " + ago(pr.generated)));
  const counts = Object.fromEntries(REM_STATES.map((s) => [s, items.filter((i) => i.state === s).length]));
  const f = $("#rem-filter"); f.textContent = "";
  [["open", `Open (${open.length})`], ["all", `All (${items.length})`],
   ...REM_STATES.filter((s) => counts[s]).map((s) => [s, `${s} (${counts[s]})`])].forEach(([k, label]) => {
    const b = el("button", { type: "button", class: remFilter === k ? "on" : "" }, label);
    b.addEventListener("click", () => { remFilter = k; remaining(pr); });
    f.append(b);
  });
  const order = (i) => REM_STATES.indexOf(i.state);
  const shown = (remFilter === "open" ? open : remFilter === "all" ? items : items.filter((i) => i.state === remFilter));
  const searching = $("#rem-q").value.trim() !== "";
  const rows = shown.filter(remMatches).sort((a, b) => (remSort.k && remCompare(a, b)) || order(a) - order(b) || ((b.total || 0) - (b.done || 0)) - ((a.total || 0) - (a.done || 0)));
  $("#rem-n").textContent = searching ? `${rows.length} of ${shown.length}` : "";
  document.querySelectorAll("#tbl-rem th[data-k]").forEach((th) => {
    const on = th.dataset.k === remSort.k;
    th.classList.toggle("sorted", on); th.classList.toggle("asc", on && remSort.asc);
    th.setAttribute("aria-sort", on ? (remSort.asc ? "ascending" : "descending") : "none");
  });
  const tb = $("#tbl-rem tbody"); tb.textContent = "";
  const colors = REM_COLOR();
  if (!rows.length) { const tr = tb.insertRow(); const c = tr.insertCell(); c.colSpan = 10; c.className = "empty"; 
    const inAll = searching ? items.filter(remMatches).length : 0;
    c.textContent = !searching ? "Nothing open — every planned chunk is on disk."
      : inAll ? `No match here; ${inAll} under “All”.` : "No download matches this search."; }
  rows.forEach((i) => {
    const tr = tb.insertRow(); tr.className = "item" + (expanded.has(i.command) ? " expanded" : "");
    tr.title = "Click for details";
    tr.addEventListener("click", () => {
      expanded.has(i.command) ? expanded.delete(i.command) : expanded.add(i.command); remaining(pr);
    });
    const c0 = tr.insertCell(); c0.className = "cmd";
    i.command.split(/(?<=,)/).forEach((part) => c0.append(part, document.createElement("wbr")));   // long lists wrap at commas
    if (i.error) c0.append(el("small", {}, i.error));
    tr.insertCell().textContent = remLane(i) || "—";
    const stLabel = remLabel(i);
    const severe = i.state === "limited" && ["server", "auth"].includes(i.limit?.kind);
    tr.insertCell().appendChild(pill(stLabel, severe ? STATUS.Empty : (colors[i.state] || STATUS.Idle)));
    const cp = tr.insertCell();
    const opn = i.open || 0, closed = (i.total || 0) - opn;
    if (i.total) {
      const p = closed > 0 ? Math.min(1, i.done / closed) : 1;
      const m = el("div", { class: "mini" + (p >= 1 ? " full" : "") }); const bar = el("i"); bar.style.width = (100 * p).toFixed(1) + "%";
      m.append(bar);
      const g = el("div", { class: "prog" }); g.append(m, el("span", { class: "pct" }, (100 * p).toFixed(p < 0.995 ? 1 : 0) + " %"));
      cp.append(g);
      if (opn) cp.append(el("small", { class: "open-note", title: "Periods still running (current year, last days): fetched again by the next run, not missing" }, `+ ${fmtInt(opn)} open period${opn > 1 ? "s" : ""}`));
    } else cp.textContent = i.state === "live" ? "continuous" : "—";
    const num = (t) => { const c = tr.insertCell(); c.className = "num"; c.textContent = t; };
    num(i.total ? `${fmtInt(i.done)} / ${fmtInt(i.total)}` : "—");
    num(i.total ? fmtInt(Math.max(0, i.total - i.done - opn)) : "—");
    num(i.rate_per_h != null && (i.pid || i.rate_per_h > 0) ? i.rate_per_h.toFixed(1) + "/h" : "—");
    num(remLast(i));
    if (i.schedule?.errors) tr.lastChild.append(el("small", { class: "run-err", title: "Errors were logged in that run; click the row for the log" }, "with errors"));
    num(remEta(i));
    if (i.schedule?.every_min) tr.lastChild.append(el("small", {}, every(i.schedule.every_min)));
    tr.insertCell().textContent = "›";
    if (expanded.has(i.command)) tb.append(detailRow(i));
  });
}

function detailRow(i) {
  const tr = el("tr", { class: "detail" }); const td = el("td"); td.colSpan = 10; tr.append(td);
  if (i.limit) {
    const L = i.limit;
    const box = el("div", { class: "limit-box " + L.kind });
    box.append(el("b", {}, L.reason.charAt(0).toUpperCase() + L.reason.slice(1) + ". "),
      document.createTextNode(`Since ${hhmm(L.at)} · ` +
        (!i.pid ? "the job has stopped; re-run it once the limit is lifted"
         : L.resume_at ? `the downloader waits and resumes around ${hhmm(L.resume_at)}` : "the downloader keeps retrying") +
        (L.message ? `. Last message: ${L.message}` : ".")));
    td.append(box);
  }
  const dl = el("dl", { class: "det" });
  const add = (k, v, cls) => { const d = el("div"); d.append(el("dt", {}, k), el("dd", cls ? { class: cls } : {}, v ?? "—")); dl.append(d); };
  add("Command", "python -m soca_fm.ingest " + i.command, "mono");
  add("Lane", i.lane ? `${i.profile} / ${i.lane}` : "started on its own");
  add("Process", i.pid === true ? "running" : i.pid ? `PID ${i.pid} · since ${String(i.started).replace("T", " ").slice(0, 16)}` : i.task ? `Windows scheduled task “${i.task}”` : "not running");
  if (i.schedule) {
    const c = i.schedule;
    add("Last run finished", c.last ? `${dayTime(c.last)}${c.errors ? " · with errors" : ""}` : "not yet");
    add("Next run", c.running_since ? `running since ${dayTime(c.running_since)}` : c.next ? `${dayTime(c.next)}${c.every_min ? ` · ${every(c.every_min)}` : ""}` : "—");
    for (const [f, x] of Object.entries(c.feeds || {})) add(`Feed ${f}`, `last ${dayTime(x.last)}${x.errors ? " (failed)" : ""} · next ${dayTime(x.next)} · ${every(x.every_min)}`);
  }
  if (i.wait) add(i.wait.state === "queued" ? "Queued" : "Waiting", waitText(i.wait));
  if (i.total) {
    add("Chunks", `${fmtInt(i.done)} done · ${fmtInt(i.open || 0)} open · ${fmtInt(Math.max(0, i.total - i.done - (i.open || 0)))} left of ${fmtInt(i.total)}`);
    add("Rate", i.rate_per_h != null ? `${i.rate_per_h.toFixed(1)} chunks / h (last 6 h)` : "measuring…");
    if (i.state !== "limited" && !i.schedule) add("ETA", i.eta_hours != null ? `${fmtEta(i.eta_hours)} · around ${hhmm(Date.now() / 1000 + i.eta_hours * 3600)}` : "—");
  }
  if (i.exit != null) add("Last exit code", String(i.exit));
  if (i.error) add("Planning error", i.error);
  if (i.log) add("Log", "data/logs/" + i.log, "mono");
  td.append(dl);
  if (i.recent?.length) td.append(el("pre", { class: "loglines" }, i.recent.join("\n")));
  return tr;
}

function render(s, hist) {
  const inv = s.inventory, live = s.live;
  const srcs = enrich(s);
  const tot = inv?.totals;
  const procs = live.processes.filter((p) => p.kind === "download");
  remaining(s.progress);
  const byStatus = (st) => srcs.filter((r) => r.status === st).length;
  $("#t-rows").textContent = fmtRows(tot?.rows);
  $("#t-series").textContent = fmtInt(tot?.series);
  $("#t-sources").textContent = fmtInt(tot?.sources);
  $("#t-sources-s").textContent = tot ? `${byStatus("Live")} live · ${byStatus("Downloading")} downloading` : " ";
  $("#t-size").textContent = fmtBytes(tot?.size_bytes);
  $("#t-files").textContent = tot ? fmtInt(tot.files) + " files" : " ";
  const nWait = procs.filter((p) => p.wait).length, nRun = procs.length - nWait;
  $("#t-running").textContent = fmtInt(nRun);
  $("#t-running-s").textContent = "download processes" + (nWait ? ` · ${nWait} queued or waiting` : "");
  $("#t-free").textContent = fmtBytes(live.disk.free_bytes);
  $("#t-free-s").textContent = "of " + fmtBytes(live.disk.total_bytes);
  if (tot) {
    const lede = $("#lede");
    lede.replaceChildren("Sentinel holds ", el("b", {}, fmtRows(tot.rows)), " rows in ", el("b", {}, fmtInt(tot.series)),
      " time series from ", el("b", {}, fmtInt(tot.sources)), " sources (", el("b", {}, fmtBytes(tot.size_bytes)),
      "). ", el("b", {}, fmtInt(nRun)), " download processes are running; ",
      el("b", {}, fmtInt(byStatus("Live"))), " live pollers keep growing the archive.");
  } else {
    $("#lede").textContent = s.scanning ? `First inventory scan in progress (${s.scan_progress}). Numbers appear when it finishes.` : "No inventory yet.";
  }
  $("#updated").textContent = inv ? `LIVE · scanned ${ago(inv.generated)}${s.scanning ? " · rescanning" : ""}` : "LIVE · first scan…";

  const withRows = srcs.filter((r) => r.rows > 0).sort((a, b) => b.rows - a.rows);
  hbar($("#c-rows"), withRows, { value: (r) => r.rows, label: (r) => r.source, log: true, fmt: fmtRows,
    color: (r) => domainColor[r.domain || "other"],
    tipLines: (r) => [`${fmtInt(r.rows)} rows · ${fmtInt(r.series)} series`, `${r.domain || "—"} · ${r.status}`, fmtBytes(r.size_bytes)] });
  $("#legend-domains").replaceChildren(...Object.entries(domainColor).map(([d, c]) => {
    const li = el("li"); const sw = el("span", { class: "sw" }); sw.style.background = c; sw.style.color = c; li.append(sw, d); return li;
  }));
  coverage($("#c-cover"), srcs);
  growth($("#c-growth"), hist);
  const dom = {};
  for (const r of srcs) dom[r.domain || "other"] = (dom[r.domain || "other"] || 0) + r.rows;
  const total = Object.values(dom).reduce((a, b) => a + b, 0) || 1;
  hbar($("#c-domains"), Object.entries(dom).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]).map(([d, v]) => ({ d, v })),
    { value: (r) => r.v, label: (r) => r.d, color: (r) => domainColor[r.d], fmt: (v) => (100 * v / total).toFixed(1) + " %",
      tipLines: (r) => [`${fmtInt(r.v)} rows`, (100 * r.v / total).toFixed(1) + " % of all rows"] });

  sourcesTable(srcs);
  procsTable(live.processes);
  logsTable(live.logs);

  $("#creds").replaceChildren(...live.credentials.map((c) => {
    const li = el("li", { class: c.configured ? "" : "off" });
    li.append(pill(c.name, c.configured ? STATUS.Updated : STATUS.Idle));
    return li;
  }));
  const dk = live.disk;
  $("#disk-path").textContent = dk.path;
  $("#disk-bar").style.width = (100 * dk.used_bytes / dk.total_bytes).toFixed(1) + "%";
  $("#disk-text").textContent = `${fmtBytes(dk.used_bytes)} used · ${fmtBytes(dk.free_bytes)} free · ${fmtBytes(dk.total_bytes)} total`;
  $("#version").textContent = live.version || "—";
  $("#scan-info").textContent = inv ? `${inv.generated.replace("T", " ")} (${inv.scan_seconds} s)` : "pending";
}

async function load() {
  try {
    const [s, h] = await Promise.all([fetch("/api/status").then((r) => r.json()), fetch("/api/history").then((r) => r.json())]);
    state = { s, h };
    render(s, h);
  } catch (e) {
    $("#lede").textContent = "Could not load status: " + e;
  }
}

const redrawRem = () => state && remaining(state.s.progress);
$("#rem-q").addEventListener("input", redrawRem);
$("#rem-col").addEventListener("change", redrawRem);
document.querySelectorAll("#tbl-rem th[data-k]").forEach((th) => th.addEventListener("click", () => {
  const k = th.dataset.k, first = !["done", "left", "rate", "last"].includes(k);   // amounts start with the largest
  if (remSort.k !== k) Object.assign(remSort, { k, asc: first });
  else if (remSort.asc === first) remSort.asc = !first;
  else remSort.k = null;                                                  // third click: default order
  redrawRem();
}));
document.querySelectorAll("#tbl-sources th").forEach((th) => th.addEventListener("click", () => {
  if (sortKey === th.dataset.k) sortAsc = !sortAsc; else { sortKey = th.dataset.k; sortAsc = false; }
  if (state) sourcesTable(enrich(state.s));
}));
$("#refresh").addEventListener("click", load);
$("#theme").addEventListener("click", () => {
  const next = theme() === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("soca-theme", next);
  PALETTE = PALETTES[next]; STATUS = STATUSES[next];
  if (state) render(state.s, state.h);
});
$("#rescan").addEventListener("click", (e) => { e.preventDefault(); fetch("/api/rescan", { method: "POST" }).then(load); });
const tabs = document.querySelectorAll(".tabs a");
const sections = [...tabs].map((a) => document.querySelector(a.getAttribute("href")));
addEventListener("scroll", () => {
  let cur = 0;
  sections.forEach((s, i) => { if (s.getBoundingClientRect().top < 120) cur = i; });
  tabs.forEach((a, i) => a.classList.toggle("active", i === cur));
}, { passive: true });
let rt;
addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => state && render(state.s, state.h), 200); });
load();
setInterval(load, 60000);
// the download plan changes every 2 min: poll it separately (small JSON)
async function loadProgress() {
  try {
    const pr = await fetch("/api/progress").then((r) => r.json());
    if (state && pr) { state.s.progress = pr; remaining(pr); }
  } catch (e) { /* keep the last view */ }
}
setInterval(loadProgress, 30000);
setInterval(() => { if (state?.s?.progress) $("#rem-when").textContent = "updated " + ago(state.s.progress.generated); }, 5000);
