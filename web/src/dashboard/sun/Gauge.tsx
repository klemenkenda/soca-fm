// The price of the hour on a scale that is the same for every day, with zero at the top: left of it whoever gives
// electricity pays for it.
import { useWords } from '../radiation/words';
import css from './sun.module.css';

const MOST = 500;
const R = 84;
const angle = (v: number) => Math.PI * (0.5 - 0.58 * (Math.min(MOST, Math.max(-MOST, v)) / MOST));
const spot = (v: number, r: number): [number, number] => [100 + r * Math.cos(angle(v)), 98 - r * Math.sin(angle(v))];
const say = (v: number, r: number) => spot(v, r).map((n) => n.toFixed(2)).join(' ');
const arc = (a: number, b: number) => `M${say(a, R)}A${R} ${R} 0 0 1 ${say(b, R)}`;

/** All in EUR/MWh; `mean`: of the day. */
export function Gauge({ price, moving, mean }: { price: number | null; moving: number | null; mean: number | null }) {
  const { t, num } = useWords();
  const beyond = price !== null && Math.abs(price) > MOST;
  return (
    <figure className={css.gauge}>
      <svg viewBox="0 0 200 128" aria-hidden="true">
        <path d={arc(-MOST, 0)} className={css.under} />
        <path d={arc(0, MOST)} className={css.scale} />
        {[-400, -200, 0, 200, 400].map((v) => (
          <g key={v}>
            <path d={`M${say(v, R - 8)}L${say(v, R - 13)}`} className={css.tick} />
            <text x={spot(v, R - 25)[0]} y={spot(v, R - 25)[1] + 3.5} textAnchor="middle">
              {num(v)}
            </text>
          </g>
        ))}
        {mean !== null && <path d={`M${say(mean, R + 9)}L${say(mean, R - 8)}`} className={css.mean} />}
        {moving !== null && (
          <g className={css.needle}>
            <path d={`M100 98L${say(moving, R - 5)}`} />
            <circle cx="100" cy="98" r="5.5" />
          </g>
        )}
      </svg>
      <figcaption>
        <strong>{price === null ? '–' : num(price)}</strong> <span>{t('sunPrice.unit')}</span>
        <small>
          {price !== null && price < 0 ? t('sunPrice.below') : mean !== null && t('sunPrice.dayMean', { v: num(mean) })}
          {beyond && ` ${t('sunPrice.beyond')}`}
        </small>
      </figcaption>
    </figure>
  );
}
