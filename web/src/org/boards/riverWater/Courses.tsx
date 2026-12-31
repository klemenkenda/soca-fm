// The course of everything the sensors measure, under each other on one axis of time, with the flow of the river at the
// nearest gauge and the air temperature nearest to it: what happens in the water is mostly their doing.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { dateFormat, formatSoon } from '../../../format';
import css from '../floods/floods.module.css';
import { valueAt } from '../floods/data';
import { pathOf } from '../floods/Waves';
import { silences, type DayAhead, type Values } from './data';
import { said } from './useNow';

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const [W, H] = [1000, 100];

export interface Course {
  key: string;
  title: string;
  /** Where it is measured, when not by the sensors. */
  where?: string;
  digits: number;
  /** The scale does not go below it. */
  floor?: number;
  unit: string | null | undefined;
  data: Values;
  /** What is forecast, as means of days. */
  ahead?: DayAhead[];
}

/** The scale of a curve: its lowest and highest value with some air; never narrower than `least`, or noise looks like an event. */
export function scaleOf(values: (number | null)[], least = 0.5, floor = -Infinity): [number, number] {
  const there = values.filter((v): v is number => v != null);
  if (there.length === 0) return [0, 1];
  const [low, high] = [Math.min(...there), Math.max(...there)];
  const more = Math.max((high - low) * 0.08, (least - (high - low)) / 2);
  return [Math.max(low - more, Math.min(floor, low)), high + more];
}

/** The forecast days, dashed, from the last measured value on, with the band around them. */
function Coming({ days, from, now, x, y }: { days: DayAhead[]; from: { t: number; x: number; y: number | null } | undefined; now: number; x: (ms: number) => number; y: (v: number) => number }) {
  // after a long silence it does not begin at a value of days ago
  const start = from?.y != null && now - from.t < 3 * HOUR ? { t: from.t, x: from.x, y: from.y } : null;
  const there = days.filter((d) => d.at > (start?.t ?? 0));
  if (there.length === 0) return null;
  const line = (of: (d: DayAhead) => number) => [...(start ? [`${start.x.toFixed(1)} ${start.y.toFixed(1)}`] : []), ...there.map((d) => `${x(d.at).toFixed(1)} ${y(of(d)).toFixed(1)}`)];
  return (
    <>
      <path className={css.band} d={`M${line((d) => d.p90).join('L')}L${line((d) => d.p10).reverse().join('L')}Z`} />
      <path className={css.coming} d={`M${line((d) => d.p50).join('L')}`} />
    </>
  );
}

export function Courses({ courses, now, days: back }: { courses: Course[]; now: number; days: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [chosen, setChosen] = useState<number | null>(null);
  // no empty days at the left where the sensors are new
  const first = Math.min(...courses.filter((c) => !c.where).map((c) => Date.parse(c.data.ts[0] ?? '') || now));
  const start = Math.max(now - back * DAY, Math.min(first, now - DAY));
  // as far as something is forecast
  const end = Math.max(now, ...courses.flatMap((c) => (c.ahead ?? []).map((d) => d.at + DAY / 2)));
  const at = Math.min(Math.max(chosen ?? now, start), end);
  const share = (x: number) => ((x - start) / (end - start)) * 100;
  const dayOf = (x: number) => new Date(x).toLocaleDateString('en-CA', { timeZone: 'Europe/Ljubljana' });
  const days: number[] = [];
  for (let x = Math.ceil(start / HOUR) * HOUR; x < end; x += HOUR) if (dayOf(x) !== dayOf(x - HOUR)) days.push(x);
  const every = Math.ceil(days.length / 7);
  const name = dateFormat(lang, { day: 'numeric', month: 'numeric', timeZone: 'Europe/Ljubljana' });
  const silent = silences(courses.filter((c) => !c.where).map((c) => c.data), now).filter((x) => x.to > start);
  const moment = dateFormat(lang, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Europe/Ljubljana' });
  const when = formatSoon(new Date(at).toISOString(), lang);
  return (
    <div>
      {silent.length > 0 && (
        <p>{t('riverWater.course.silent', { spans: silent.map(({ from, to }) => (to === now ? t('riverWater.course.since', { from: moment.format(from) }) : t('riverWater.course.between', { from: moment.format(from), to: moment.format(to) }))).join('; ') })}</p>
      )}
      <label className={css.when}>
        <span>{t('riverWater.course.at')} <b>{name.format(at)}, {when}</b></span>
        <input type="range" min={start} max={end} step={HOUR} value={at} aria-valuetext={`${name.format(at)}, ${when}`} onChange={(e) => setChosen(Number(e.target.value))} />
        <button type="button" disabled={chosen === null} onClick={() => setChosen(null)}>{t('riverWater.course.now')}</button>
      </label>
      {courses.map(({ key, title, where, digits, floor, unit, data, ahead = [] }) => {
        const scale = scaleOf([...data.value, ...ahead.flatMap((d) => [d.p10, d.p90])], undefined, floor);
        const coming = at > now ? ahead.find((d) => Math.abs(at - d.at) <= DAY / 2) : undefined;
        const value = at > now ? coming?.p50 : valueAt(data.ts, data.value, at);
        const y = (v: number) => H - ((v - scale[0]) / (scale[1] - scale[0])) * H;
        const points = data.ts.map((s, i) => ({ t: Date.parse(s), x: share(Date.parse(s)) * (W / 100), y: data.value[i] == null ? null : y(data.value[i]!) })).filter((p) => p.t >= start);
        return (
          <figure key={key} className={css.row}>
            <figcaption>
              <b>{title}</b>
              <span className={css.reading}>{value == null ? '–' : said(value, unit, digits, lang)}</span>
              {coming && <small>{t('riverWater.course.coming')}</small>}
              {where && <small>{where}</small>}
              <small>{t('riverWater.course.scale', { low: said(scale[0], unit, digits, lang), high: said(scale[1], unit, digits, lang) })}</small>
            </figcaption>
            <div
              className={css.plot}
              onPointerMove={(e) => {
                const box = e.currentTarget.getBoundingClientRect();
                if (box.width > 0 && (e.pointerType === 'mouse' || e.buttons > 0)) setChosen(start + ((e.clientX - box.left) / box.width) * (end - start));
              }}
            >
              <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={t('riverWater.course.of', { what: title })}>
                {days.map((d) => <path key={d} className={css.day} d={`M${share(d) * (W / 100)} 0V${H}`} />)}
                <Coming days={ahead} from={points.findLast((p) => p.y != null)} now={now} x={(ms) => share(ms) * (W / 100)} y={y} />
                <path className={css.measured} d={pathOf(points)} />
                {end > now && <path className={css.nowLine} d={`M${share(now) * (W / 100)} 0V${H}`} />}
              </svg>
              <i className={css.cursor} style={{ left: `${share(at)}%` }} />
            </div>
          </figure>
        );
      })}
      <div className={css.axis} aria-hidden="true">
        {days.filter((_, i) => i % every === 0).map((d) => <span key={d} style={{ left: `${share(d)}%` }}>{name.format(d)}</span>)}
      </div>
    </div>
  ); // prettier-ignore
}
