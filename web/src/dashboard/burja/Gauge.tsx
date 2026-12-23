// The gust on a scale that is the same for every storm, with the usual range and the storm's strongest gust on it.
import css from './burja.module.css';
import type { Storms } from './data';
import { useWords } from '../radiation/words';
import { kmh } from './wind';

const MOST = 160;
const R = 84;
const angle = (v: number) => Math.PI * (1.08 - 1.16 * (Math.min(MOST, Math.max(0, v)) / MOST));
const spot = (v: number, r: number): [number, number] => [100 + r * Math.cos(angle(v)), 98 - r * Math.sin(angle(v))];
const say = (v: number, r: number) => spot(v, r).map((n) => n.toFixed(2)).join(' ');
const arc = (a: number, b: number) => `M${say(a, R)}A${R} ${R} 0 ${angle(a) - angle(b) > Math.PI ? 1 : 0} 1 ${say(b, R)}`;

/** All in m/s. */
export function Gauge({ gust, usual, top }: { gust: number | null; usual: NonNullable<Storms['usual']>; top: number }) {
  const { t, num } = useWords();
  return (
    <figure className={css.gauge}>
      <svg viewBox="0 0 200 128" aria-hidden="true">
        <path d={arc(0, MOST)} className={css.scale} />
        <path d={arc(kmh(usual.low), kmh(usual.high))} className={css.usual} />
        {[0, 40, 80, 120, 160].map((v) => (
          <g key={v}>
            <path d={`M${say(v, R - 8)}L${say(v, R - 13)}`} className={css.tick} />
            <text x={spot(v, R - 23)[0]} y={spot(v, R - 23)[1] + 3.5} textAnchor="middle">
              {v}
            </text>
          </g>
        ))}
        <path d={`M${say(kmh(top), R + 9)}L${say(kmh(top), R - 8)}`} className={css.top} />
        {gust !== null && (
          <g className={css.needle}>
            <path d={`M100 98L${say(kmh(gust), R - 5)}`} />
            <circle cx="100" cy="98" r="5.5" />
          </g>
        )}
      </svg>
      <figcaption>
        <strong>{gust === null ? '–' : num(kmh(gust))}</strong> <span>{t('burja.unit')}</span>
        <small>{t('burja.usual', { low: num(kmh(usual.low)), high: num(kmh(usual.high)) })}</small>
      </figcaption>
    </figure>
  );
}
