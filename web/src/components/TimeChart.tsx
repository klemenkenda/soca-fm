// The curve itself (uPlot). Loaded only where a chart is shown, so the first page stays small.
import 'uplot/dist/uPlot.min.css';

import { useEffect, useRef } from 'react';
import uPlot from 'uplot';

import { axisLabel, around, formatNumber, locale, withGaps } from '../format';
import { temperatureColour } from '../colours';
import { useTheme } from '../hooks';
import { placeNames } from './lineNames';
import type { Limits } from './remarks';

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
  /** Drawn on from the data: dashed, with its band, and a line where the measured values end. */
  forecast?: Forecast;
  /** Values that are a limit and no measurement: open triangles at the limit, off the curve (`value` has holes there). */
  limits?: Limits;
}

export interface Forecast {
  issued: string;
  /** The last measured value: the forecast is drawn only after it. */
  from: string;
  ts: string[];
  value: (number | null)[];
  min: (number | null)[];
  max: (number | null)[];
}

const LINE_INK: Record<string, string> = { info: '--muted', warning: '--cat-2', alarm: '--rose' };
/** A threshold further above the data than this many times its range is listed, not drawn: it would flatten the curve. */
const REACH = 1.5;

const ZONE = 'Europe/Ljubljana';

export default function TimeChart(props: TimeChartProps) {
  const { ts, value, min, max, unit, localDay, periodS, lang, label, lines, forecast, limits } = props;
  const host = useRef<HTMLDivElement>(null);
  const [theme] = useTheme();

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const seconds = ts.map((t) => Date.parse(t) / 1000);
    const band = !!(min && max);
    const gapped = withGaps(
      seconds,
      [value, ...(band ? [min!, max!] : []), ...(limits ? [limits.value] : [])],
      periodS,
    );
    const css = getComputedStyle(el);
    const ink = (name: string) => css.getPropertyValue(name).trim();
    // a dashboard gives every series a colour of its own (`--tone`)
    const tone = /^#[0-9a-f]{6}$/i.exec(ink('--tone'))?.[0];
    const line = tone ?? ink('--cyan');
    const bandFill = tone ? `${tone}33` : ink('--band');
    // a curve of temperature has at every height the colour of that temperature, as the maps do
    const degrees = unit === '°C';
    const stroke = (u: uPlot): CanvasGradient | string => {
      const { min: low, max: high } = u.scales.y ?? {};
      if (!degrees || low == null || high == null || !(high > low) || !u.bbox.height) return line;
      const ramp = u.ctx.createLinearGradient(0, u.bbox.top + u.bbox.height, 0, u.bbox.top);
      for (let i = 0; i <= 16; i++) ramp.addColorStop(i / 16, temperatureColour(low + (i / 16) * (high - low)));
      return ramp;
    };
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
      {
        label,
        stroke,
        width: degrees ? 2.4 : tone ? 2 : 1.6,
        spanGaps: false,
        points: { show: gapped.ts.length < 80 || !!limits }, // between two limits a value has no line
        ...(tone && !degrees && !limits && { fill: `${tone}1f`, fillTo: (u: uPlot) => u.scales.y?.min ?? 0 }),
      },
    ];
    if (band) {
      const faint = { stroke: 'transparent', points: { show: false }, spanGaps: false };
      series.push({ ...faint, label: 'min' }, { ...faint, label: 'max' });
    }
    // not drawn as a series, but the scale reaches to it
    if (limits) series.push({ label: 'limit', stroke: 'transparent', points: { show: false } });
    let columns = [gapped.ts, ...gapped.columns] as uPlot.AlignedData;
    const bands: uPlot.Band[] = band ? [{ series: [3, 2], fill: bandFill }] : [];
    if (forecast) {
      const at = series.length;
      const faint = { stroke: 'transparent', points: { show: false }, spanGaps: false };
      series.push(
        {
          label: 'forecast',
          stroke,
          width: tone || degrees ? 2.2 : 1.8,
          dash: [5, 4],
          spanGaps: false,
          points: { show: forecast.ts.length < 20 }, // far apart: the line between them says nothing
        },
        { ...faint, label: 'forecast min' },
        { ...faint, label: 'forecast max' },
      );
      bands.push({ series: [at + 2, at + 1], fill: bandFill });
      // the two have their own times; `join` leaves holes that are no gaps
      columns = uPlot.join([
        columns,
        [forecast.ts.map((t) => Date.parse(t) / 1000), forecast.value, forecast.min, forecast.max] as uPlot.AlignedData,
      ]);
    }
    // the y scale reaches to the thresholds near the data, so a coming warning is in sight
    const known = [...value, ...(limits?.value ?? []), ...(min ?? []), ...(max ?? []), ...(forecast?.min ?? []), ...(forecast?.max ?? [])].filter(
      (v): v is number => v != null,
    );
    const lo = Math.min(...known);
    const hi = Math.max(...known);
    const span = Math.max(hi - lo, Math.abs(hi) * 0.1, 1e-9);
    const drawn = (lines ?? []).filter((l) => l.value <= hi + REACH * span && l.value >= lo - REACH * span);
    const yRange = (_u: uPlot, a: number, b: number): uPlot.Range.MinMax => {
      const top = Math.max(b, ...drawn.map((l) => l.value));
      // below a limit the value may be anything down to nothing: the picture shows that room
      const bottom = Math.min(limits && a > 0 ? 0 : a, ...drawn.map((l) => l.value));
      const pad = (top - bottom) * 0.06 || 1;
      return [bottom - pad, top + pad];
    };
    const drawLines = (u: uPlot) => {
      const ctx = u.ctx;
      const ratio = devicePixelRatio || 1;
      ctx.save();
      ctx.font = `${11 * ratio}px 'Public Sans Variable', sans-serif`;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'top';
      const heights = drawn.map((l) => Math.round(u.valToPos(l.value, 'y', true)) + 0.5);
      const names = placeNames(
        drawn.map((l, i) => ({ y: heights[i]!, width: ctx.measureText(l.label).width })),
        { left: u.bbox.left, right: u.bbox.left + u.bbox.width - 4 * ratio, bottom: u.bbox.top + u.bbox.height },
        11 * ratio,
        4 * ratio,
      );
      drawn.forEach((l, i) => {
        const y = heights[i]!;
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
        ctx.fillText(l.label, names[i]!.right, names[i]!.top);
      });
      limits?.value.forEach((v, i) => {
        if (v == null) return;
        const word = limits.word[i];
        const [x, y] = [u.valToPos(seconds[i]!, 'x', true), u.valToPos(v, 'y', true)];
        const [half, tall] = [4.5 * ratio, (word === 'above_range' ? -8 : 8) * ratio];
        ctx.setLineDash([]);
        ctx.lineWidth = 1.5 * ratio;
        ctx.strokeStyle = line;
        ctx.beginPath();
        ctx.moveTo(x - half, y);
        ctx.lineTo(x + half, y);
        ctx.lineTo(x, y + tall);
        ctx.closePath();
        ctx.stroke();
      });
      if (forecast) {
        const x = Math.round(u.valToPos(Date.parse(forecast.from) / 1000, 'x', true)) + 0.5;
        ctx.strokeStyle = ink('--muted');
        ctx.lineWidth = ratio;
        ctx.setLineDash([2 * ratio, 3 * ratio]);
        ctx.beginPath();
        ctx.moveTo(x, u.bbox.top);
        ctx.lineTo(x, u.bbox.top + u.bbox.height);
        ctx.stroke();
      }
      ctx.restore();
    };
    const plot = new uPlot(
      {
        width: el.clientWidth || 600,
        height: 260,
        // a narrow chart has no room beside it for half of the last label
        ...(el.clientWidth > 0 && el.clientWidth < 440 && { padding: [null, 34, null, null] as uPlot.Padding }),
        tzDate: (t) => uPlot.tzDate(new Date(t * 1000), zone),
        legend: { show: false },
        cursor: { y: false },
        scales: { x: { time: true, range: (_u, a, b) => around(a, b, periodS) }, y: { range: yRange } },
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
        bands,
      },
      columns,
      el,
    );
    const watch = new ResizeObserver(() => plot.setSize({ width: el.clientWidth, height: 260 }));
    watch.observe(el);
    return () => {
      watch.disconnect();
      plot.destroy();
    };
  }, [ts, value, min, max, unit, localDay, periodS, lang, label, lines, forecast, limits, theme]);

  return <div ref={host} role="img" aria-label={label} />;
}
