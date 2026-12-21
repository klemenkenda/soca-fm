// The curve itself (uPlot). Loaded only where a chart is shown, so the first page stays small.
import 'uplot/dist/uPlot.min.css';

import { useEffect, useRef } from 'react';
import uPlot from 'uplot';

import { axisLabel, formatNumber, locale, withGaps } from '../format';
import { useTheme } from '../hooks';

export interface TimeChartProps {
  /** ISO instants. */
  ts: string[];
  value: (number | null)[];
  /** The band of a bucketed answer. */
  min?: (number | null)[] | null;
  max?: (number | null)[] | null;
  unit: string;
  /** Daily values labelled by the local day are drawn on a UTC axis, so the day does not move. */
  localDay: boolean;
  periodS?: number | null;
  lang: string;
  label: string;
  /** Horizontal lines: warning in orange, alarm in red, info grey and dashed. */
  lines?: { value: number; level: string; label: string }[];
}

const LINE_INK: Record<string, string> = { info: '--muted', warning: '--cat-2', alarm: '--rose' };
/** A threshold further above the data than this many times its range is listed, not drawn: it would flatten the curve. */
const REACH = 1.5;

const ZONE = 'Europe/Ljubljana';

export default function TimeChart(props: TimeChartProps) {
  const { ts, value, min, max, unit, localDay, periodS, lang, label, lines } = props;
  const host = useRef<HTMLDivElement>(null);
  const [theme] = useTheme();

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const seconds = ts.map((t) => Date.parse(t) / 1000);
    const band = !!(min && max);
    const gapped = withGaps(seconds, band ? [value, min!, max!] : [value], periodS);
    const css = getComputedStyle(document.documentElement);
    const ink = (name: string) => css.getPropertyValue(name).trim();
    const zone = localDay ? 'UTC' : ZONE;
    // the labels follow the range that is drawn, not the ticks: a narrow chart may have one tick only
    const tick = (plot: uPlot, splits: number[]) => {
      const lo = plot.scales.x?.min ?? splits[0] ?? 0;
      const hi = plot.scales.x?.max ?? splits.at(-1) ?? 0;
      const format = new Intl.DateTimeFormat(locale(lang), { ...axisLabel(hi - lo, localDay), timeZone: zone });
      return splits.map((s) => format.format(s * 1000));
    };
    const axis = {
      stroke: ink('--muted'),
      grid: { stroke: ink('--line'), width: 1 },
      ticks: { stroke: ink('--line') },
    };
    const series: uPlot.Series[] = [
      {},
      { label, stroke: ink('--cyan'), width: 1.6, spanGaps: false, points: { show: gapped.ts.length < 80 } },
    ];
    if (band) {
      const faint = { stroke: 'transparent', points: { show: false }, spanGaps: false };
      series.push({ ...faint, label: 'min' }, { ...faint, label: 'max' });
    }
    // the y scale reaches to the thresholds near the data, so a coming warning is in sight
    const known = [...value, ...(min ?? []), ...(max ?? [])].filter((v): v is number => v != null);
    const lo = Math.min(...known);
    const hi = Math.max(...known);
    const span = Math.max(hi - lo, Math.abs(hi) * 0.1, 1e-9);
    const drawn = (lines ?? []).filter((l) => l.value <= hi + REACH * span && l.value >= lo - REACH * span);
    const yRange = (_u: uPlot, a: number, b: number): uPlot.Range.MinMax => {
      const top = Math.max(b, ...drawn.map((l) => l.value));
      const bottom = Math.min(a, ...drawn.map((l) => l.value));
      const pad = (top - bottom) * 0.06 || 1;
      return [bottom - pad, top + pad];
    };
    const drawLines = (u: uPlot) => {
      const ctx = u.ctx;
      const ratio = devicePixelRatio || 1;
      ctx.save();
      ctx.font = `${11 * ratio}px 'Public Sans Variable', sans-serif`;
      ctx.textAlign = 'right';
      for (const l of drawn) {
        const y = Math.round(u.valToPos(l.value, 'y', true)) + 0.5;
        const colour = ink(LINE_INK[l.level] ?? '--muted');
        ctx.strokeStyle = colour;
        ctx.lineWidth = (l.level === 'info' ? 1 : 1.5) * ratio;
        ctx.setLineDash(
          l.level === 'info' ? [4 * ratio, 4 * ratio] : l.level === 'warning' ? [8 * ratio, 4 * ratio] : [],
        );
        ctx.beginPath();
        ctx.moveTo(u.bbox.left, y);
        ctx.lineTo(u.bbox.left + u.bbox.width, y);
        ctx.stroke();
        ctx.fillStyle = colour;
        ctx.fillText(l.label, u.bbox.left + u.bbox.width - 4 * ratio, y - 4 * ratio);
      }
      ctx.restore();
    };
    const plot = new uPlot(
      {
        width: el.clientWidth || 600,
        height: 260,
        tzDate: (t) => uPlot.tzDate(new Date(t * 1000), zone),
        legend: { show: false },
        cursor: { y: false },
        scales: { x: { time: true }, y: { range: yRange } },
        hooks: { draw: [drawLines] },
        axes: [
          { ...axis, space: 110, values: (u, splits) => tick(u, splits) },
          {
            ...axis,
            size: 64,
            values: (_u, splits) => splits.map((v) => formatNumber(v, lang, 3)),
            label: unit,
            labelSize: 18,
            font: '12px Public Sans Variable, sans-serif',
            labelFont: '12px Public Sans Variable, sans-serif',
          },
        ],
        series,
        bands: band ? [{ series: [3, 2], fill: ink('--band') }] : undefined,
      },
      [gapped.ts, ...gapped.columns] as uPlot.AlignedData,
      el,
    );
    const watch = new ResizeObserver(() => plot.setSize({ width: el.clientWidth, height: 260 }));
    watch.observe(el);
    return () => {
      watch.disconnect();
      plot.destroy();
    };
  }, [ts, value, min, max, unit, localDay, periodS, lang, label, lines, theme]);

  return <div ref={host} role="img" aria-label={label} />;
}
