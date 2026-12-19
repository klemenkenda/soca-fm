"use strict";
// Warning / alarm thresholds in uPlot charts, shared by the sensor explorer and the catalogue.
const SocaThresholds = (() => {
  const COLOR = { dark: { limit: "#a3b1c6", warning: "#fbbf24", alarm: "#fb7185" },
                  light: { limit: "#64748b", warning: "#b45309", alarm: "#be123c" } };
  const DASH = { limit: [2, 4], warning: [8, 5], alarm: [] };
  const PERIOD = { "1h": "hourly mean", "8h": "8-hour mean", "1d": "daily mean", reading: "" };
  const theme = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
  const fmt = (v) => v.toLocaleString("en-US", { maximumSignificantDigits: 4 });
  const consec = (t) => (t.persist > 1 ? `${t.persist} ${t.period === "1d" ? "days" : "hours"} in a row` : "");
  // thresholds of equal value (PM: warning on one day, alarm after three) share one line
  function lines(ths) {
    const m = new Map();
    for (const t of ths || []) m.set(t.value, (m.get(t.value) || []).concat(t));
    return [...m].map(([value, ts]) => ({ value, ts, level: ts.some((t) => t.level === "warning") ? "warning" : ts[0].level }));
  }
  const text = (l) => {
    const names = l.ts.map((t) => t.level + (consec(t) ? ` (${consec(t)})` : "")).join(" / ");
    return `${names} ${fmt(l.value)}` + (l.ts[0].how === "mean" ? ` · ${PERIOD[l.ts[0].period]}` : "");
  };
  // y range: the data, plus every threshold that does not squash the data into a flat line
  function range(ths) {
    return (u, lo, hi) => {
      if (lo == null || hi == null) return [0, 1];
      for (const l of lines(ths)) if (l.value <= 4 * Math.max(Math.abs(lo), Math.abs(hi))) { lo = Math.min(lo, l.value); hi = Math.max(hi, l.value); }
      const pad = (hi - lo || Math.abs(hi) || 1) * 0.08;
      return [lo >= 0 ? Math.max(0, lo - pad) : lo - pad, hi + pad];
    };
  }
  function plugin(ths, unit) {
    return { hooks: { draw: [(u) => {
      const { ctx, bbox } = u, r = window.devicePixelRatio || 1, max = u.scales.y.max, off = [];
      ctx.save();
      ctx.beginPath(); ctx.rect(bbox.left, bbox.top, bbox.width, bbox.height); ctx.clip();
      ctx.font = `600 ${10.5 * r}px Inter, system-ui, sans-serif`; ctx.textAlign = "right"; ctx.textBaseline = "alphabetic";
      const label = (s, y, color) => {
        const w = ctx.measureText(s).width, x = bbox.left + bbox.width - 6 * r;
        ctx.globalAlpha = 0.82; ctx.fillStyle = theme() === "light" ? "#ffffff" : "#11141d";
        ctx.fillRect(x - w - 4 * r, y - 10 * r, w + 8 * r, 13 * r);
        ctx.globalAlpha = 1; ctx.fillStyle = color; ctx.fillText(s, x, y);
      };
      for (const l of lines(ths)) {
        const color = COLOR[theme()][l.level];
        if (l.value > max) { off.push(l); continue; }
        const y = Math.round(u.valToPos(l.value, "y", true));
        ctx.strokeStyle = color; ctx.lineWidth = 1.5 * r; ctx.setLineDash(DASH[l.level].map((d) => d * r));
        ctx.beginPath(); ctx.moveTo(bbox.left, y); ctx.lineTo(bbox.left + bbox.width, y); ctx.stroke(); ctx.setLineDash([]);
        label(text(l), y - 4 * r > bbox.top + 10 * r ? y - 4 * r : y + 12 * r, color);
      }
      // thresholds far above the data: named at the top edge instead of drawn
      off.forEach((l, i) => label(`↑ ${text(l)} ${unit || ""}`, bbox.top + (12 + i * 14) * r, COLOR[theme()][l.level]));
      ctx.restore();
    }] } };
  }
  // source of the numbers, under the chart
  function note(ths, unit) {
    if (!ths?.length) return null;
    const p = document.createElement("p"); p.className = "th-note";
    ths.forEach((t) => {
      const s = document.createElement("span"); s.className = `th-${t.level}`;
      s.textContent = `${t.level}: ${t.label} ${fmt(t.value)} ${unit || t.unit}` +
        [PERIOD[t.period], consec(t)].filter(Boolean).map((x) => `, ${x}`).join("");
      s.title = t.note || ""; p.append(s);
    });
    const src = new Map(ths.map((t) => [t.url, t.basis.replace(/, section.*/, "")]));
    for (const [url, name] of src) { const a = document.createElement("a"); a.href = url; a.target = "_blank"; a.rel = "noopener"; a.textContent = name; p.append(a); }
    if (!ths.some((t) => t.official)) p.append("Shown for comparison; this series raises no warnings.");
    return p;
  }
  const when = (t) => PERIOD[t.period] && (t.how === "mean" ? `mean of the last ${t.period === "1d" ? 24 : 8} h` : t.how === "max" ? `highest ${PERIOD[t.period]} of the day` : PERIOD[t.period]);
  return { range, plugin, note, fmt, when, color: (l) => COLOR[theme()][l] };
})();
