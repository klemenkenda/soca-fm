// Every day of the winter: how high the dust was, and whether there was an inversion.
import { useMemo, type KeyboardEvent } from 'react';

import { ticks, useWidth } from '../buoy/parts';
import { useWords } from '../radiation/words';
import css from './basin.module.css';
import { DAY, inverted, type Day, type Usual } from './data';
import type { Ahead } from './Curves';

const [LEFT, RIGHT, TOP, HIGH] = [40, 10, 10, 128];

export function Strip({ days, usual, ahead, day, onDay }: { days: readonly Day[]; usual: Usual; ahead: readonly Ahead[]; day: number; onDay: (d: number) => void }) {
  const { t, num, date, month } = useWords();
  const { ref, width } = useWidth();
  // the days to come: the mean of the middle values, only of days that are forecast for the most part
  const next = useMemo(() => {
    const of = new Map<number, number[]>();
    for (const a of ahead) of.set(Math.floor(a.i / 24), [...(of.get(Math.floor(a.i / 24)) ?? []), a.middle]);
    return [...of].filter(([, v]) => v.length >= 12).map(([d, v]) => ({ d, v: v.reduce((a, b) => a + b, 0) / v.length }));
  }, [ahead]);
  const first = days[0]?.date ?? 0;
  const n = Math.max(days.length, (next.at(-1)?.d ?? 0) + 1, day + 1);
  const most = Math.max(60, ...days.map((d) => d.pm10 ?? 0)) * 1.05;
  const wide = Math.max(1, width - LEFT - RIGHT) / n;
  const y = (v: number) => TOP + (1 - v / most) * (HIGH - TOP);
  const here = days[day];
  const dayDate = date(first + day * DAY);
  const says = here ? t(here.pm10 === null ? 'basin.sayNone' : inverted(here) ? 'basin.sayWith' : 'basin.sayWithout', { day: dayDate, v: here.pm10 === null ? '' : num(here.pm10) }) : dayDate;
  const keys = (e: KeyboardEvent) => {
    const to = { ArrowLeft: day - 1, ArrowDown: day - 1, ArrowRight: day + 1, ArrowUp: day + 1, PageDown: day - 7, PageUp: day + 7, Home: 0, End: n - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onDay(Math.min(n - 1, Math.max(0, to)));
  };
  return (
    <div ref={ref} className={css.strip}>
      <h4>{t('basin.stripTitle')}</h4>
      <p className={css.key}>
        <i data-kind="with" /> {t('basin.with')} <i data-kind="without" /> {t('basin.without')} {days.some((d) => d.pm10 !== null && inverted(d) === null) && <><i data-kind="unknown" /> {t('basin.keyUnknown')}</>} {next.length > 0 && <><i data-kind="ahead" /> {t('basin.keyAhead')}</>} <i data-kind="middle" /> {t('basin.keyMiddle')}
      </p>
      {width > 0 && (
        <svg
          width={width}
          height={HIGH + 24}
          role="slider"
          tabIndex={0}
          aria-label={t('basin.stripLabel')}
          aria-valuemin={0}
          aria-valuemax={n - 1}
          aria-valuenow={day}
          aria-valuetext={says}
          onKeyDown={keys}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture?.(e.pointerId);
            onDay(Math.min(n - 1, Math.max(0, Math.floor((e.clientX - e.currentTarget.getBoundingClientRect().left - LEFT) / wide))));
          }}
          onPointerMove={(e) => e.buttons > 0 && onDay(Math.min(n - 1, Math.max(0, Math.floor((e.clientX - e.currentTarget.getBoundingClientRect().left - LEFT) / wide))))}
        >
          {ticks(0, most, 4).map((v) => (
            <g key={v}>
              <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
              <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                {v}
              </text>
            </g>
          ))}
          <path d={`M${LEFT} ${y(usual.middle)}H${width - RIGHT}`} className={css.middle} />
          <rect x={LEFT + day * wide} y={TOP - 4} width={Math.max(3, wide)} height={HIGH - TOP + 8} className={css.here} />
          {days.map((d, i) =>
            d.pm10 === null ? (
              <circle key={i} cx={LEFT + (i + 0.5) * wide} cy={HIGH - 3} r="1.4" className={css.missing} />
            ) : (
              <rect key={i} x={LEFT + i * wide + 0.5} y={y(d.pm10)} width={Math.max(1, wide - 1)} height={HIGH - y(d.pm10)} className={css.bar} data-kind={inverted(d) === null ? 'unknown' : inverted(d) ? 'with' : 'without'} />
            ),
          )}
          {next.filter((a) => days[a.d]?.pm10 == null).map((a) => (
            <rect key={a.d} x={LEFT + a.d * wide + 0.5} y={y(a.v)} width={Math.max(1, wide - 1)} height={HIGH - y(a.v)} className={css.bar} data-kind="ahead" />
          ))}
          {days.map((d, i) => {
            const at = new Date(d.date);
            return at.getUTCDate() === 1 ? (
              <text key={i} x={LEFT + i * wide} y={HIGH + 17}>
                {month(d.date)}
              </text>
            ) : null;
          })}
        </svg>
      )}
    </div>
  );
}
