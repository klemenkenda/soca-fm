// The instrument: a needle on a scale that is the same everywhere on the page, with the usual level marked on it.
import type { Usual } from './data';
import css from './radiation.module.css';
import { useWords } from './words';

export const MOST = 300;
/** nSv/h: above it for an hour, our system warns. */
export const WARNING = 250;
const R = 84;
const angle = (v: number) => Math.PI * (1.08 - 1.16 * (Math.min(MOST, Math.max(0, v)) / MOST));
const spot = (v: number, r: number) => `${(100 + r * Math.cos(angle(v))).toFixed(2)} ${(98 - r * Math.sin(angle(v))).toFixed(2)}`;
const arc = (a: number, b: number, r: number) => `M${spot(a, r)}A${r} ${r} 0 ${angle(a) - angle(b) > Math.PI ? 1 : 0} 1 ${spot(b, r)}`;

export function Gauge({ value, usual, guess, sub }: { value: number | null; usual: Usual; guess?: number | null; sub?: string }) {
  const { t, num } = useWords();
  return (
    <figure className={css.gauge}>
      <svg viewBox="0 0 200 128" aria-hidden="true">
        <path d={arc(0, MOST, R)} className={css.scale} />
        <path d={arc(usual.low, usual.high, R)} className={css.usual} />
        {[0, 50, 100, 150, 200, 250, 300].map((v) => (
          <g key={v}>
            <path d={`M${spot(v, R - 8)}L${spot(v, R - 13)}`} className={css.tick} />
            <text x={spot(v, R - 23).split(' ')[0]} y={Number(spot(v, R - 23).split(' ')[1]) + 3.500} textAnchor="middle">
              {v}
            </text>
          </g>
        ))}
        {guess != null && <path d={`M${spot(guess, R + 9)}L${spot(guess, R - 8)}`} className={css.guess} />}
        {value !== null && (
          <g className={css.needle}>
            <path d={`M100 98L${spot(value, R - 5)}`} />
            <circle cx="100" cy="98" r="5.500" />
          </g>
        )}
      </svg>
      <figcaption>
        <strong>{value === null ? '–' : num(value)}</strong> <span>{t('radiation.unit')}</span>
        <small>{sub ?? t('radiation.usualIs', { middle: num(usual.middle), low: num(usual.low), high: num(usual.high) })}</small>
      </figcaption>
    </figure>
  );
}
