// The dust on one scale for every winter, with the range that is usual from November to February.
import { useWords } from '../radiation/words';
import css from './basin.module.css';
import type { Usual } from './data';

const [MOST, R] = [120, 84];
const angle = (v: number) => Math.PI * (1.08 - 1.16 * (Math.min(MOST, Math.max(0, v)) / MOST));
const spot = (v: number, r: number): [number, number] => [100 + r * Math.cos(angle(v)), 98 - r * Math.sin(angle(v))];
const say = (v: number, r: number) => spot(v, r).map((n) => n.toFixed(2)).join(' ');
const arc = (a: number, b: number) => `M${say(a, R)}A${R} ${R} 0 ${angle(a) - angle(b) > Math.PI ? 1 : 0} 1 ${say(b, R)}`;

export function Gauge({ pm10, usual, hourly, forecast }: { pm10: number | null; usual: Usual; hourly: boolean; forecast: { low: number; high: number } | null }) {
  const { t, num } = useWords();
  return (
    <figure className={css.gauge}>
      <svg viewBox="0 0 200 128" aria-hidden="true">
        <path d={arc(0, MOST)} className={css.scale} />
        <path d={arc(usual.low, usual.high)} className={css.usual} />
        {[0, 30, 60, 90, 120].map((v) => (
          <g key={v}>
            <path d={`M${say(v, R - 8)}L${say(v, R - 13)}`} className={css.tick} />
            <text x={spot(v, R - 23)[0]} y={spot(v, R - 23)[1] + 3.5} textAnchor="middle">
              {v}
            </text>
          </g>
        ))}
        {pm10 !== null && (
          <g className={css.needle}>
            <path d={`M100 98L${say(pm10, R - 5)}`} />
            <circle cx="100" cy="98" r="5.5" />
          </g>
        )}
      </svg>
      <figcaption>
        <strong>{pm10 === null ? '–' : num(pm10)}</strong> <span>{t('basin.unit')}</span>
        <small>{forecast ? t('basin.gaugeAhead', { low: num(forecast.low), high: num(forecast.high) }) : t(hourly ? 'basin.gaugeHour' : 'basin.gaugeDay')}</small>
        <small>{t('basin.usual', { low: num(usual.low), high: num(usual.high) })}</small>
      </figcaption>
    </figure>
  );
}
