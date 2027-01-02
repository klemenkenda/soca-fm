// Five days around the chosen hour, one row below the other: three temperatures, dust, wind and rain. No row has two scales.
import { useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';

import { line, ticks, useWidth } from '../buoy/parts';
import { kmh } from '../../format';
import { useWords } from '../radiation/words';
import css from './basin.module.css';
import { HOUR, type Hours, type Usual } from './data';

/** One hour of the forecast of the dust: the middle, and where 8 of 10 should lie. */
export interface Ahead {
  i: number;
  low: number;
  middle: number;
  high: number;
}
const [LEFT, RIGHT, LONG] = [40, 10, 120];

export function Curves({ h, dust, ahead, usual, time, end, onTime }: { h: Hours; dust: readonly (number | null)[]; ahead: readonly Ahead[]; usual: Usual; time: number; end: number; onTime: (v: number) => void }) {
  const { t, num, clock, date, short } = useWords();
  const { ref, width } = useWidth();
  const held = useRef(false);
  const fit = (v: number) => Math.max(0, Math.min(Math.floor(end / 24) * 24 + 24 - LONG, Math.floor(v / 24) * 24 - 48));
  const [kept, keep] = useState(() => fit(time));
  // the window stays while the hour is well inside it, so that a drag does not move it away
  const from = time < kept || time > kept + LONG - 1 ? fit(time) : kept;
  if (from !== kept) keep(from);
  const inner = Math.max(1, width - LEFT - RIGHT);
  const first = Date.parse(h.first);
  const still = useMemo(() => {
    const x = (i: number) => LEFT + ((i - from) / LONG) * inner;
    const cut = (v: readonly (number | null)[]) => v.slice(from, from + LONG + 1);
    const some = [h.city, h.hill, h.mountain].flatMap(cut).filter((v): v is number => v !== null);
    const [low, high] = some.length ? [Math.min(...some) - 1, Math.max(...some) + 1] : [-5, 10];
    const temp = (v: number) => 24 + (1 - (v - low) / (high - low)) * 126;
    const next = ahead.filter((a) => a.i >= from && a.i <= from + LONG);
    const most = Math.max(60, ...cut(dust).map((v) => v ?? 0), ...next.map((a) => a.high)) * 1.05;
    const pm = (v: number) => 188 + (1 - v / most) * 92;
    const blown = h.wind.map((v) => (v == null ? null : kmh(v)));
    const windy = Math.max(15, ...cut(blown).map((v) => v ?? 0));
    const wind = (v: number) => 318 + (1 - v / windy) * 40;
    const wet = Math.max(2, ...cut(h.rain).map((v) => v ?? 0));
    const curve = (v: readonly (number | null)[], y: (v: number) => number) => line(cut(v).map((p, n) => (p === null ? null : [x(from + n), y(p)])));
    const warm = [];
    for (let i = from; i < Math.min(h.city.length - 1, from + LONG); i++) {
      const [a, b, c, d] = [h.city[i], h.mountain[i], h.city[i + 1], h.mountain[i + 1]];
      if (a == null || b == null || c == null || d == null || (b <= a && d <= c)) continue;
      warm.push(`M${x(i)} ${temp(a)}L${x(i)} ${temp(Math.max(a, b))}L${x(i + 1)} ${temp(Math.max(c, d))}L${x(i + 1)} ${temp(c)}Z`);
    }
    return (
      <>
        <path d={warm.join('')} className={css.warm} />
        {ticks(low, high, 5).map((v) => (
          <g key={`t${v}`}>
            <path d={`M${LEFT} ${temp(v)}H${width - RIGHT}`} className={css.rule} />
            <text x={LEFT - 6} y={temp(v) + 4} textAnchor="end">
              {num(Math.round(v) || 0)}
            </text>
          </g>
        ))}
        {ticks(0, most, 3).map((v) => (
          <g key={`p${v}`}>
            <path d={`M${LEFT} ${pm(v)}H${width - RIGHT}`} className={css.rule} />
            <text x={LEFT - 6} y={pm(v) + 4} textAnchor="end">
              {v}
            </text>
          </g>
        ))}
        <rect x={LEFT} width={inner} y={pm(Math.min(most, usual.high))} height={pm(usual.low) - pm(Math.min(most, usual.high))} className={css.usualBand} />
        <path d={curve(h.hill, temp)} className={css.line} data-kind="hill" />
        <path d={curve(h.mountain, temp)} className={css.line} data-kind="mountain" />
        <path d={curve(h.city, temp)} className={css.line} data-kind="city" />
        <path d={curve(dust, pm)} className={css.line} data-kind="dust" />
        {next.length > 1 && <path d={`M${next.map((a) => `${x(a.i)} ${pm(a.high)}`).join('L')}L${[...next].reverse().map((a) => `${x(a.i)} ${pm(a.low)}`).join('L')}Z`} className={css.spread} />}
        {next.length > 1 && <path d={line(next.map((a) => [x(a.i), pm(a.middle)]))} className={css.line} data-kind="ahead" />}
        <path d={`M${LEFT} 358H${width - RIGHT}M${LEFT} 412H${width - RIGHT}`} className={css.rule} />
        <path d={curve(blown, wind)} className={css.line} data-kind="wind" />
        <text x={LEFT - 6} y={wind(windy) + 5} textAnchor="end">
          {num(windy)}
        </text>
        {cut(h.rain).map((v, n) => (v ?? 0) > 0 && n < LONG && <rect key={n} x={x(from + n)} width={Math.max(1, inner / LONG - 0.5)} y={412 - (v! / wet) * 34} height={(v! / wet) * 34} className={css.rain} />)}
        <text x={LEFT - 6} y={383} textAnchor="end">
          {num(wet)}
        </text>
        {(['temperatures', 'dust', 'wind', 'rain'] as const).map((k, n) => (
          <text key={k} x={LEFT} y={[13, 178, 308, 374][n]} className={css.row}>
            {t(`basin.row.${k}`)}
          </text>
        ))}
        {Array.from({ length: LONG / 24 + 1 }, (_, d) => (
          <g key={d}>
            <path d={`M${x(from + d * 24)} 20V412`} className={css.rule} data-day="" />
            {d < LONG / 24 && (
              <text x={x(from + d * 24) + inner / 10} y={430} textAnchor="middle">
                {short(first + (from + d * 24 + 12) * HOUR)}
              </text>
            )}
          </g>
        ))}
      </>
    );
  }, [h, dust, ahead, usual, from, inner, width, first, num, short, t]);
  const point = (e: PointerEvent<SVGSVGElement>) => onTime(Math.min(end, Math.max(0, Math.round(from + ((e.clientX - e.currentTarget.getBoundingClientRect().left - LEFT) / inner) * LONG))));
  const keys = (e: KeyboardEvent) => {
    const to = { ArrowLeft: time - 1, ArrowDown: time - 1, ArrowRight: time + 1, ArrowUp: time + 1, PageDown: time - 24, PageUp: time + 24 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onTime(Math.round(to));
  };
  const now = first + time * HOUR;
  const x = LEFT + ((time - from) / LONG) * inner;
  return (
    <div ref={ref} className={css.curves}>
      <h4>{t('basin.hoursTitle')}</h4>
      <p className={css.key}>
        {(['city', 'hill', 'mountain'] as const).map((k) => (
          <span key={k}>
            <i data-line={k} /> {t(`basin.place.${k}`)}
          </span>
        ))}
        <span>
          <i data-kind="warm" /> {t('basin.keyWarm')}
        </span>
      </p>
      {width > 0 && (
        <svg
          width={width}
          height={438}
          role="slider"
          tabIndex={0}
          aria-label={t('basin.hoursLabel')}
          aria-valuemin={0}
          aria-valuemax={end}
          aria-valuenow={Math.round(time)}
          aria-valuetext={`${date(now)}, ${clock(now)}`}
          onKeyDown={keys}
          onPointerDown={(e) => {
            held.current = true;
            e.currentTarget.setPointerCapture?.(e.pointerId);
            point(e);
          }}
          onPointerMove={(e) => held.current && point(e)}
          onPointerUp={() => (held.current = false)}
          onPointerCancel={() => (held.current = false)}
        >
          {still}
          <g className={css.now} transform={`translate(${x.toFixed(1)} 0)`}>
            <path d="M0 20V412" />
            <circle cy="18" r="6" />
          </g>
        </svg>
      )}
    </div>
  );
}
