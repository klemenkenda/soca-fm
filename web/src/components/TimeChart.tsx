// The curve itself (uPlot). Loaded only where a chart is shown, so the first page stays small.
import 'uplot/dist/uPlot.min.css';

import { useEffect, useRef } from 'react';
import uPlot from 'uplot';

import { formatNumber, locale, withGaps } from '../format';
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
}

const ZONE = 'Europe/Ljubljana';

export default function TimeChart(props: TimeChartProps) {
  const { ts, value, min, max, unit, localDay, periodS, lang, label } = props;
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
    const tick = (splits: number[]) => {
      const span = (splits.at(-1) ?? 0) - (splits[0] ?? 0);
      const how: Intl.DateTimeFormatOptions =
        span < 2 * 86400
          ? { hour: '2-digit', minute: '2-digit' }
          : span < 12 * 86400 && !localDay
            ? { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' }
            : span < 300 * 86400
            ? { day: 'numeric', month: 'short' }
            : { month: 'short', year: 'numeric' };
      const format = new Intl.DateTimeFormat(locale(lang), { ...how, timeZone: zone });
      return splits.map((s) => format.format(s * 1000));
    };
    const axis = { stroke: ink('--muted'), grid: { stroke: ink('--line'), width: 1 }, ticks: { stroke: ink('--line') } };
    const series: uPlot.Series[] = [{}, { label, stroke: ink('--cyan'), width: 1.6, spanGaps: false, points: { show: gapped.ts.length < 80 } }];
    if (band) {
      const faint = { stroke: 'transparent', points: { show: false }, spanGaps: false };
      series.push({ ...faint, label: 'min' }, { ...faint, label: 'max' });
    }
    const plot = new uPlot(
      {
        width: el.clientWidth || 600,
        height: 260,
        tzDate: (t) => uPlot.tzDate(new Date(t * 1000), zone),
        legend: { show: false },
        cursor: { y: false },
        scales: { x: { time: true } },
        axes: [
          { ...axis, space: 110, values: (_u, splits) => tick(splits) },
          { ...axis, size: 64, values: (_u, splits) => splits.map((v) => formatNumber(v, lang, 3)), label: unit, labelSize: 18, font: '12px Inter Variable, sans-serif', labelFont: '12px Inter Variable, sans-serif' },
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
  }, [ts, value, min, max, unit, localDay, periodS, lang, label, theme]);

  return <div ref={host} role="img" aria-label={label} />;
}
