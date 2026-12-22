// How good forecasts are, as papers show it: a group of bars for every prediction horizon, a colour for every model,
// the names beside the chart.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { formatNumber } from '../../format';
import css from './horizon.module.css';

export interface HorizonSet {
  key: string;
  name: string;
  colour: string;
  /** what the legend shows in place of the name */
  label?: ReactNode;
  points: { lead: number; value: number }[];
}

/** Two digits: an error is not known to more. */
export const rough = (v: number, lang: string) => formatNumber(Number(v.toPrecision(2)), lang, 3);

/** Round marks that reach over all values, with 0 among them. */
export function marks(values: number[]): number[] {
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  const span = high - low || 1;
  const size = 10 ** Math.floor(Math.log10(span / 3));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * size).find((s) => span / s <= 6)!;
  const first = Math.floor(low / step + 1e-9);
  const last = Math.ceil(high / step - 1e-9);
  return Array.from({ length: last - first + 1 }, (_, i) => Number(((first + i) * step).toPrecision(6)));
}

const H = 300;
const TOP = 12;
const BOTTOM = 48;
const LEFT = 58;

export function HorizonBars({ title, axis, sets, format }: {
  title: string;
  /** what the height is: "R²" */
  axis: string;
  sets: HorizonSet[];
  format: (v: number) => string;
}) {
  const { t, i18n } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(560);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const seen = new ResizeObserver(([entry]) => entry && setWidth(Math.max(240, entry.contentRect.width)));
    seen.observe(el);
    return () => seen.disconnect();
  }, []);

  const leads = [...new Set(sets.flatMap((s) => s.points.map((p) => p.lead)))].sort((a, b) => a - b);
  if (leads.length === 0) return null;
  const scale = marks(sets.flatMap((s) => s.points.map((p) => p.value)));
  const low = scale[0]!;
  const high = scale.at(-1)!;
  const y = (v: number) => TOP + ((high - v) / (high - low)) * (H - TOP - BOTTOM);
  const band = (width - LEFT) / leads.length;
  const bar = Math.min(48, (band * 0.8) / sets.length);
  const range = (lead: number) => t(`forecast.leads.${lead}`);
  const said = sets
    .map((s) => `${s.name}: ${[...s.points].sort((a, b) => a.lead - b.lead).map((p) => `${range(p.lead)} ${format(p.value)}`).join(', ')}`)
    .join('; ');
  return (
    <figure className={css.figure}>
      <figcaption>{title}</figcaption>
      <div className={css.body}>
        <div className={css.chart} ref={box}>
          <svg viewBox={`0 0 ${width} ${H}`} height={H} role="img" aria-label={`${title}. ${said}`}>
            {scale.map((v) => (
              <g key={v}>
                <line className={v === 0 ? css.zero : css.grid} x1={LEFT} x2={width} y1={y(v)} y2={y(v)} />
                <text x={LEFT - 8} y={y(v) + 4} textAnchor="end">
                  {formatNumber(v, i18n.language, 3)}
                </text>
              </g>
            ))}
            <text transform={`translate(13 ${(TOP + H - BOTTOM) / 2}) rotate(-90)`} textAnchor="middle" className={css.axis}>
              {axis}
            </text>
            {leads.map((lead, i) => {
              const middle = LEFT + band * (i + 0.5);
              return (
                <g key={lead}>
                  {sets.map((s, k) => {
                    const v = s.points.find((p) => p.lead === lead)?.value;
                    if (v == null) return null;
                    const x = middle - (bar * sets.length) / 2 + bar * k;
                    const text = format(v);
                    return (
                      <g key={s.key}>
                        <title>{`${s.name}, ${range(lead)}: ${text}`}</title>
                        <rect
                          x={x}
                          y={Math.min(y(v), y(0))}
                          width={Math.max(2, bar - 1)}
                          height={Math.max(1.5, Math.abs(y(v) - y(0)))}
                          fill={s.colour}
                        />
                        {bar >= 5.8 * text.length && (
                          <text className={css.value} x={x + bar / 2} y={v < 0 ? y(v) + 13 : y(v) - 4} textAnchor="middle">
                            {text}
                          </text>
                        )}
                      </g>
                    );
                  })}
                  <text x={middle} y={H - BOTTOM + 18} textAnchor="middle">
                    {range(lead)}
                  </text>
                </g>
              );
            })}
            <text x={(LEFT + width) / 2} y={H - 6} textAnchor="middle" className={css.axis}>
              {t('forecasts.horizon')}
            </text>
          </svg>
        </div>
        <ul className={css.legend}>
          {sets.map((s) => (
            <li key={s.key}>
              <i className={css.key} style={{ background: s.colour }} aria-hidden="true" />
              {s.label ?? s.name}
            </li>
          ))}
        </ul>
      </div>
    </figure>
  );
}
