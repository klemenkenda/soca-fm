// How good forecasts are by how far ahead they look: a line for every quantity or model over the hours ahead. A time
// range (7 to 24 hours) is a point in its middle. A pointer over it names the range and the numbers.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import css from './horizon.module.css';

export interface HorizonLine {
  key: string;
  name: string;
  colour: string;
  /** the one that the page is about */
  strong?: boolean;
  href?: ReactNode;
  points: { lead: number; value: number }[];
}

/** The hours of a range of lead times, by its first hour. */
const RANGE: Record<number, [number, number]> = { 1: [0, 6], 7: [6, 24], 25: [24, 48], 49: [48, 72], 73: [72, 168] };
export const known = (lead: number) => lead in RANGE;
const middle = (lead: number) => (RANGE[lead]![0] + RANGE[lead]![1]) / 2;

const H = 210;
const TOP = 16;
const BOTTOM = 40;
const LEFT = 38;

/** Round steps from `lo` to at least `hi`: three to five of them. */
export function ticks(lo: number, hi: number): number[] {
  const span = hi - lo || 1;
  const size = 10 ** Math.floor(Math.log10(span / 3));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * size).find((s) => span / s <= 4.5)!;
  const out = [];
  for (let i = Math.round(lo / step); ; i++) {
    out.push(Number((i * step).toPrecision(6)));
    if (i * step >= hi - step * 1e-6) return out;
  }
}

/** Labels at the end of the lines, at least `gap` apart, each as near to its line as that allows. */
export function apart(ys: number[], gap: number, max: number): number[] {
  const order = ys.map((_, i) => i).sort((a, b) => ys[a]! - ys[b]!);
  const out = [...ys];
  for (let k = 1; k < order.length; k++) out[order[k]!] = Math.max(out[order[k]!]!, out[order[k - 1]!]! + gap);
  let limit = max;
  for (const i of [...order].reverse()) {
    out[i] = Math.min(out[i]!, limit);
    limit = out[i]! - gap;
  }
  return out;
}

export function HorizonPlot({ title, measure, lines, format, floor }: {
  title?: string;
  /** what the height is: "RMSE, cm" */
  measure: string;
  lines: HorizonLine[];
  format: (v: number) => string;
  /** The axis starts at 0 when this is not given; else at the lowest value, but not below this. */
  floor?: number;
}) {
  const { t } = useTranslation();
  const box = useRef<HTMLElement>(null);
  const [width, setWidth] = useState(420);
  const [over, setOver] = useState<number | null>(null);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const seen = new ResizeObserver(([entry]) => entry && setWidth(Math.max(220, entry.contentRect.width)));
    seen.observe(el);
    return () => seen.disconnect();
  }, []);

  const leads = [...new Set(lines.flatMap((l) => l.points.map((p) => p.lead)))].sort((a, b) => a - b);
  if (leads.length === 0) return null;
  const values = lines.flatMap((l) => l.points.map((p) => p.value));
  const low = floor === undefined ? 0 : Math.min(0, Math.max(floor, Math.min(...values)));
  const marks = floor === undefined ? ticks(0, Math.max(...values)) : [-0.5, 0, 0.5, 1].filter((v) => v >= low - 0.5 && v >= floor);
  const bottom = marks[0]!;
  const top = marks.at(-1)!;
  const many = lines.length > 1;
  // names stand at the ends of the lines where there is room for them, else below
  const named =
    many &&
    width >= 520 &&
    lines.every((l) => l.name.length <= 28 && l.points.some((p) => p.lead === leads.at(-1)));
  const right = named ? 200 : 40;
  const end = RANGE[leads.at(-1)!]![1];
  const x = (hour: number) => LEFT + (hour / end) * (width - LEFT - right);
  const y = (v: number) => H - BOTTOM - ((Math.max(v, bottom) - bottom) / (top - bottom)) * (H - BOTTOM - TOP);
  const drawn = [...lines].sort((a, b) => Number(!!a.strong) - Number(!!b.strong)); // the strong one on top
  const last = lines.map((l) => l.points.reduce((a, b) => (b.lead > a.lead ? b : a), l.points[0]!));
  const ends = apart(last.map((p) => y(p.value)), 16, H - BOTTOM - 2);
  const rangeName = (lead: number) => t(`forecast.leads.${lead}`);
  const said = lines
    .map((l) => `${l.name}: ${[...l.points].sort((a, b) => a.lead - b.lead).map((p) => `${rangeName(p.lead)} ${format(p.value)}`).join(', ')}`)
    .join('; ');
  const hour = over === null ? 0 : x(middle(over));

  return (
    <figure className={css.plot} ref={box}>
      <figcaption>
        {title && <>{title} </>}
        <span>{measure}</span>
      </figcaption>
      <svg viewBox={`0 0 ${width} ${H}`} height={H} role="img" aria-label={`${title ? `${title}, ` : ''}${measure}. ${said}`} onMouseLeave={() => setOver(null)}>
        {marks.map((v) => (
          <g key={v}>
            <line className={v === 0 ? css.base : css.grid} x1={LEFT} x2={width - right} y1={y(v)} y2={y(v)} />
            <text x={LEFT - 8} y={y(v) + 4} textAnchor="end">
              {format(v)}
            </text>
          </g>
        ))}
        {Array.from({ length: end / 24 + 1 }, (_, i) => i * 24).map((h) => (
          <text key={h} x={x(h)} y={H - BOTTOM + 17} textAnchor="middle">
            {h}
          </text>
        ))}
        <text x={(LEFT + width - right) / 2} y={H - 5} textAnchor="middle">
          {t('forecasts.hoursAhead')}
        </text>
        {over !== null && <line className={css.guide} x1={hour} x2={hour} y1={TOP} y2={H - BOTTOM} />}
        {drawn.map((l) => {
          const points = [...l.points].sort((a, b) => a.lead - b.lead);
          const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(middle(p.lead)).toFixed(1)} ${y(p.value).toFixed(1)}`).join('');
          return (
            <g key={l.key}>
              {!many && points.length > 1 && (
                <path
                  d={`${path}L${x(middle(points.at(-1)!.lead)).toFixed(1)} ${y(bottom)}L${x(middle(points[0]!.lead)).toFixed(1)} ${y(bottom)}Z`}
                  fill={l.colour}
                  opacity={0.12}
                />
              )}
              <path className={l.strong ? `${css.line} ${css.strong}` : css.line} d={path} stroke={l.colour} />
              {points.map((p) => (
                <circle key={p.lead} className={css.dot} cx={x(middle(p.lead))} cy={y(p.value)} r={l.strong || !many ? 5 : 4.5} fill={l.colour} />
              ))}
              {!many &&
                points.map((p, i) => (
                  // the first beside the numbers of the axis, the later ones off the rising line
                  <text
                    key={p.lead}
                    className={css.value}
                    x={x(middle(p.lead)) + (i === 0 ? -5 : i === 1 ? 0 : 6)}
                    y={y(p.value) - 10}
                    textAnchor={i === 0 ? 'start' : i === 1 ? 'middle' : 'end'}
                  >
                    {format(p.value)}
                  </text>
                ))}
            </g>
          );
        })}
        {named &&
          lines.map((l, i) => (
            <text key={l.key} x={x(middle(last[i]!.lead)) + 12} y={ends[i]! + 4}>
              <tspan className={css.value} fontWeight={600}>
                {format(last[i]!.value)}
              </tspan>{' '}
              {l.name}
            </text>
          ))}
        {leads.map((lead) => (
          <rect
            key={lead}
            x={x(RANGE[lead]![0])}
            y={0}
            width={x(RANGE[lead]![1]) - x(RANGE[lead]![0])}
            height={H - BOTTOM}
            fill="transparent"
            onMouseEnter={() => setOver(lead)}
            onClick={() => setOver(lead)}
          />
        ))}
      </svg>
      {over !== null && (
        <div className={css.tip} style={hour < width / 2 ? { left: hour + 12 } : { right: width - hour + 12 }}>
          <strong>{t('forecasts.rangeAhead', { range: rangeName(over) })}</strong>
          {lines.map((l) => {
            const p = l.points.find((q) => q.lead === over);
            return (
              p && (
                <span key={l.key}>
                  <i className={css.key} style={{ background: l.colour }} aria-hidden="true" />
                  {l.name}
                  <b>{format(p.value)}</b>
                </span>
              )
            );
          })}
        </div>
      )}
      {many && (!named || lines.some((l) => l.href)) && (
        <ul className={css.legend}>
          {lines.map((l) => (
            <li key={l.key}>
              <i className={css.key} style={{ background: l.colour }} aria-hidden="true" />
              {l.href ?? l.name}
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}
