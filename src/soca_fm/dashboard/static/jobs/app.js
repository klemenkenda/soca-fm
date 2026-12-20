// SOČA-FM jobs page: what the scheduler runs, from /api/jobs. Plain JS, no libraries.
"use strict";
const $ = (s) => document.querySelector(s);
function el(tag, cls, ...kids) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  e.append(...kids.filter((k) => k != null));
  return e;
}
let data = null, shift = 0, dlFilter = "Open";
const opened = new Set();

// sentinel's clock is not exact: every time is shown on the visitor's clock, via the server's "now"
const local = (t) => t + shift;
const nowS = () => Date.now() / 1000;
function span(s) {
  s = Math.max(0, s);
  if (s < 90) return Math.round(s) + " s";
  if (s < 5400) return Math.round(s / 60) + " min";
  if (s < 172800) return (s / 3600).toFixed(s < 36000 ? 1 : 0) + " h";
  return Math.round(s / 86400) + " d";
}
function clock(t) {
  const d = new Date(local(t) * 1000), hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? hm : d.toLocaleDateString([], { day: "numeric", month: "short" }) + " " + hm;
}
const since = (t) => span(nowS() - local(t));
const until = (t) => { const d = local(t) - nowS(); return d < 20 ? "now" : "in " + span(d); };
const every = (m) => "every " + (m < 60 ? m + " min" : m < 1440 ? m / 60 + " h" : m === 1440 ? "day" : m / 1440 + " days");
const short = (n) => n >= 1e6 ? (n / 1e6).toFixed(1) + " M" : n >= 1e3 ? (n / 1e3).toFixed(1) + " k" : String(n || 0);

function pill(text, color) {
  const d = el("span", "dot2");
  d.style.background = color;
  return el("span", "pill", d, text);
}
const COLORS = { running: "var(--cyan)", "by hand": "var(--cyan)", ok: "var(--emerald)", warning: "var(--amber)", critical: "var(--rose)",
  waiting: "var(--amber)", queued: "var(--slate)", paused: "var(--slate)", standby: "var(--slate)", complete: "var(--emerald)", idle: "var(--slate)" };

function stateOf(j, s) {
  if (j.paused) return pill("paused", COLORS.paused);
  if (j.standby) return pill("standby", COLORS.standby);
  if (j.health === "critical") return pill("failing", COLORS.critical);
  if (j.health === "warning") return pill("late", COLORS.warning);
  if (j.state === "by hand") return pill("first round", COLORS.running);
  if (j.state === "running") return pill(s.kind === "loop" ? "polling" : "running", COLORS.running);
  return j.fails ? pill("retrying", COLORS.warning) : pill("on schedule", COLORS.ok);
}

// ------------------------------------------------------------------ parts
function problems(d) {
  const box = $("#problems"), open = d.alerts.open;
  box.replaceChildren(...open.map((p) => {
    const e = el("div", "problem " + p.level, el("b", "", p.title), p.text || "");
    if (p.since) e.append(el("br"), el("span", "", `since ${clock(p.since)} (${since(p.since)})` + (p.mailed ? " · e-mail sent" : "")));
    return e;
  }));
  if (d.alerts.mail_error) box.append(el("div", "problem warning", el("b", "", "Alert e-mails cannot be sent"), d.alerts.mail_error));
  if (!box.children.length) box.append(el("div", "allgood", el("span", "", "No problems: all jobs run as planned.")));
  if ("Notification" in window && Notification.permission === "default") {
    const b = el("button", "", "Notify me on this computer");
    b.type = "button";
    b.title = "Shows a desktop notification when a job fails, while a SOČA·FM page is open";
    b.addEventListener("click", async () => { await Notification.requestPermission(); render(); });
    box.lastChild.append(b);
  }
}

function feedAge(j, f) { const t = (j.feeds || {})[f]; return t ? nowS() - local(t) : null; }

function tiles(d) {
  const names = Object.keys(d.services), ok = names.filter((n) => d.jobs[n].health === "ok" || d.jobs[n].health == null);
  let fresh = 0, total = 0;
  for (const n of names) {
    if (!d.services[n].critical) continue;
    for (const [f, lim] of Object.entries(d.services[n].limits)) { total++; const a = feedAge(d.jobs[n], f); if (a != null && a <= lim * 60) fresh++; }
  }
  const dl = Object.values(d.downloads || {}), run = dl.filter((x) => x.state === "running" || x.state === "by hand").length;
  const left = dl.filter((x) => x.state !== "complete").length;
  const next = names.filter((n) => d.services[n].kind === "every" && d.jobs[n].next).sort((a, b) => d.jobs[a].next - d.jobs[b].next)[0];
  const up = d.peer && d.peer.ok;
  const T = [
    ["Services healthy", `${ok.length} / ${names.length}`, ok.length < names.length, "live services and the system itself"],
    ["Current-data feeds", `${fresh} / ${total}`, fresh < total, "received in time"],
    ["Downloads running", run, false, `${left} of ${dl.length} not complete`],
    ["Next run", next ? until(d.jobs[next].next) : "—", false, next || ""],
    ["Backup", d.peer && d.peer.name ? (up ? "up" : "silent") : "—", d.peer && d.peer.name && !up, d.peer && d.peer.seen ? `atena, seen ${since(d.peer.seen)} ago` : "atena"],
    ["Scheduler", d.age_s < 180 ? "running" : "stopped", !(d.age_s < 180), `sentinel up ${since(d.boot)} · ${Math.round(d.free_gb)} GB free`],
  ];
  $("#tiles").replaceChildren(...T.map(([k, v, bad, s]) => el("div", "tile", el("p", "k", k), el("p", "v" + (bad ? " bad" : ""), String(v)), el("p", "s", s))));
}

function feeds(d) {
  $("#feeds").replaceChildren(...Object.entries(d.services).filter(([, s]) => s.critical).map(([n, s]) => {
    const j = d.jobs[n], boxes = el("div", "boxes");
    for (const [f, lim] of Object.entries(s.limits)) {
      const a = feedAge(j, f), cls = a == null ? "none" : a > lim * 60 ? "over" : a > lim * 45 ? "soon" : "";
      const b = el("div", "box " + cls, el("b", "", a == null ? "no data yet" : span(a)), el("span", "", f.replace(/_/g, " ")));
      b.title = `overdue after ${span(lim * 60)}` + (a == null ? "" : `, last data ${clock(j.feeds[f])}`);
      boxes.append(b);
    }
    return el("div", "feedrow", el("p", "", n, el("small", "", s.title)), boxes);
  }));
}

async function logInto(cell, job) {
  const pre = el("pre", "loglines", "loading…");
  cell.append(pre);
  try {
    const r = await fetch("/api/jobs/log?job=" + encodeURIComponent(job)).then((x) => x.json());
    pre.textContent = r.lines.length ? r.lines.join("\n") : "No log yet (jobs started by hand write to another log).";
    pre.scrollTop = pre.scrollHeight;
  } catch (e) { pre.textContent = "Could not load the log: " + e; }
}
function row(tbody, job, name, cells, width) {
  const b = el("button", "open", name), tr = el("tr", "item", el("td", "", b, cells.shift()), ...cells);
  b.type = "button";
  b.setAttribute("aria-expanded", opened.has(job));
  tr.addEventListener("click", () => { opened.has(job) ? opened.delete(job) : opened.add(job); render(); });
  tbody.push(tr);
  if (opened.has(job)) {
    const td = el("td");
    td.colSpan = width;
    logInto(td, job);
    tbody.push(el("tr", "detail", td));
  }
}
const num = (main, sub, bad) => el("td", "num", main, sub ? el("small", bad ? "bad" : "", sub) : null);

function strip(runs) {
  const s = el("div", "strip");
  for (const [a, b, exit, errors, writes, rows] of (runs || []).slice(-20)) {
    const bad = exit !== 0 || (errors && !writes), i = el("i", bad ? "bad" : errors ? "warn" : "");
    i.title = `${clock(a)}, ${span(b - a)}: ${bad ? "failed" : errors ? errors + " errors" : "ok"}, ${short(rows)} rows`;
    s.append(i);
  }
  return s;
}

function live(d) {
  const out = [];
  for (const [n, s] of Object.entries(d.services)) {
    const j = d.jobs[n], loop = s.kind === "loop", web = n === "dashboard";
    const ok = loop ? j.last_write : j.last_ok, crashes = (j.restarts || []).filter((t) => nowS() - local(t) < 86400).length;
    const last = web ? num("—") : ok ? num(clock(ok), since(ok) + " ago") : num("—");
    const next = j.paused || j.standby || web ? num("—") : j.state === "running" && !loop ? num("running now", "for " + since(j.last_start))
      : j.state === "by hand" ? num("running now") : j.next ? num(clock(j.next), until(j.next)) : num("—");
    const recent = el("td", "", loop ? el("small", "", crashes ? `${crashes} restarts in 24 h` : "runs all the time") : strip(d.runs[n]));
    if (j.last_error) recent.append(el("small", "bad", j.last_error.slice(0, 140)));
    row(out, n, n, [el("small", "", s.title), el("td", "", stateOf(j, s)), el("td", "", web ? "always" : every(s.every)), last, next, recent], 6);
  }
  $("#tbl-live tbody").replaceChildren(...out);
}

const ORDER = ["running", "by hand", "waiting", "queued", "paused", "idle", "complete"];
function downloads(d) {
  const all = Object.entries(d.downloads || {}).sort((a, b) => ORDER.indexOf(a[1].state) - ORDER.indexOf(b[1].state));
  const sets = { Open: (x) => x.state !== "complete", Running: (x) => x.state === "running" || x.state === "by hand", Waiting: (x) => ["waiting", "queued", "paused"].includes(x.state),
    Complete: (x) => x.state === "complete", All: () => true };
  $("#dl-filter").replaceChildren(...Object.entries(sets).map(([k, f]) => {
    const b = el("button", k === dlFilter ? "on" : "", `${k} (${all.filter(([, x]) => f(x)).length})`);
    b.type = "button";
    b.addEventListener("click", () => { dlFilter = k; render(); });
    return b;
  }));
  const out = [];
  for (const [c, x] of all.filter(([, x]) => sets[dlFilter](x))) {
    const p = x.plan && x.plan.total ? x.plan : null, td = el("td");
    if (p) {
      const pct = 100 * (p.done + p.open) / p.total, bar = el("i");
      bar.style.width = pct + "%";
      td.append(el("div", "prog", el("div", "mini" + (pct >= 100 ? " full" : ""), bar), el("span", "pct", (pct > 99.9 && pct < 100 ? 99.9 : pct).toFixed(pct < 100 ? 1 : 0) + " %")),
        el("small", "", `${(p.done + p.open).toLocaleString("en")} of ${p.total.toLocaleString("en")} parts`));
    } else td.append(el("small", "", x.state === "complete" ? "done" : "size not known"));
    if (x.last_error) td.append(el("small", "bad", x.last_error.slice(0, 140)));
    row(out, x.job || c, c, [el("small", "", x.lane || ""), el("td", "", pill(x.state === "by hand" ? "running" : x.state, COLORS[x.state] || COLORS.idle)), td,
      x.last_end ? num(clock(x.last_end), since(x.last_end) + " ago") : num("—"), x.next ? num(clock(x.next), until(x.next)) : num("—")], 5);
  }
  $("#tbl-dl tbody").replaceChildren(...out);
}

function backup(d) {
  const p = d.peer || {}, dl = el("dl", "kv");
  const add = (k, v) => dl.append(el("dt", "", k), el("dd", "", v));
  if (!p.name) return $("#backup").replaceChildren(el("p", "s", "Not connected yet."));
  add("Last contact", p.seen ? `${clock(p.seen)} (${since(p.seen)} ago)` : "never");
  add("Polls taken over", p.pulled ? `${p.pulled}, last ${clock(p.pulled_at)}` : "none so far");
  for (const [n, j] of Object.entries(p.jobs || {})) {
    add(n, j.state === "standby" ? "standby: starts if sentinel goes down" : j.idle_s == null ? "not collecting yet"
      : `last data ${span(j.idle_s + nowS() - local(p.seen))} ago` + (j.health && j.health !== "ok" ? " (failing)" : ""));
  }
  $("#backup").replaceChildren(dl);
}

function solved(d) {
  $("#solved").replaceChildren(...(d.solved.length ? d.solved.map((p) => el("li", "", p.title,
    el("small", "", `${clock(p.since)} to ${clock(p.until)} (${span(p.until - p.since)})`))) : [el("li", "", "None yet")]));
}

function render() {
  if (!data) return;
  if (data.restricted) {
    document.querySelectorAll("main.jobs > section").forEach((s, i) => { s.hidden = i > 0; });
    $("#problems").replaceChildren(el("div", "problem warning", el("b", "", "This page is for operators"),
      "Open /ops-login?token=… once with the operators' token; this browser then stays signed in for 30 days."));
    $("#updated").textContent = data.age_s != null && data.age_s < 180 ? "scheduler running" : "scheduler stopped";
    return;
  }
  if (!data.services) { $("#problems").replaceChildren(el("div", "problem critical", el("b", "", "The scheduler has not run yet"))); return; }
  for (const f of [problems, tiles, feeds, live, downloads, backup, solved]) f(data);
  $("#updated").textContent = data.age_s < 180 ? "live" : "scheduler stopped";
}
async function load() {
  try {
    data = await fetch("/api/jobs").then((r) => r.json());
    shift = nowS() - data.now;
    render();
  } catch (e) { $("#updated").textContent = "no connection"; }
}
$("#theme").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("soca-theme", next);
});
load();
setInterval(() => { if (!document.hidden) load(); }, 20000);
