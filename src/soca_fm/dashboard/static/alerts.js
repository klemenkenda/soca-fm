// Notification bar for open problems, on every page. Reads /api/alerts once a minute.
"use strict";
(() => {
  const KEY = "soca-alerts-hidden", SEEN = "soca-alerts-notified";
  const load = (store, k) => { try { return JSON.parse(store.getItem(k)) || []; } catch { return []; } };
  const nav = document.querySelector('.appnav a[href="/jobs/"]');
  const onJobs = location.pathname.startsWith("/jobs");
  let bar = null;

  function badge(open) {
    if (!nav) return;
    nav.querySelector(".nbadge")?.remove();
    if (!open.length) return;
    const b = document.createElement("span");
    b.className = "nbadge" + (open.some((p) => p.level === "critical") ? " critical" : "");
    b.textContent = open.length;
    b.title = open.map((p) => p.title).join("\n");
    nav.append(b);
  }

  function show(open) {
    const hidden = load(sessionStorage, KEY);
    const crit = open.filter((p) => p.level === "critical" && !hidden.includes(p.key + p.since));
    bar?.remove();
    bar = null;
    if (!crit.length || onJobs) return;       // the Jobs page lists them itself
    bar = document.createElement("div");
    bar.className = "alertbar";
    bar.setAttribute("role", "alert");
    const text = document.createElement("a"), b = document.createElement("b"), x = document.createElement("button");
    text.href = "/jobs/";
    b.textContent = crit[0].title;
    text.append(b, crit.length > 1 ? ` and ${crit.length - 1} more` : "", " · open Jobs");
    x.type = "button";
    x.textContent = "Hide";
    x.addEventListener("click", () => {
      sessionStorage.setItem(KEY, JSON.stringify([...hidden, ...crit.map((p) => p.key + p.since)]));
      bar.remove();
    });
    bar.append(text, x);
    document.querySelector("header.top").after(bar);
  }

  // desktop notification, only if the visitor switched it on (button on the Jobs page)
  function notify(open) {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    const seen = load(localStorage, SEEN), crit = open.filter((p) => p.level === "critical");
    for (const p of crit) if (!seen.includes(p.key + p.since)) new Notification("SOČA·FM: " + p.title, { body: p.text, tag: p.key });
    localStorage.setItem(SEEN, JSON.stringify(crit.map((p) => p.key + p.since)));
  }

  async function tick() {
    let a;
    try {
      a = await fetch("/api/alerts").then((r) => r.json());
    } catch { return; }
    if (a.restricted) {          // not an operator: how many and how bad, no more
      badge(Array.from({ length: a.count }, () => ({ level: a.worst, title: "Open problem" })).slice(0, 99));
      return;
    }
    badge(a.open); show(a.open); notify(a.open);
  }
  tick();
  setInterval(tick, 60000);
})();
