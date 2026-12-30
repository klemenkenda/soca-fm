// One day of sun, water and price: the valley moves with the hours, and so do the gauge and the two pictures below.
import { useMemo, useState } from 'react';

import { Link } from '../../components/Link';
import { useMe } from '../../api/queries';
import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { useWidth } from '../buoy/parts';
import power from '../power/power.module.css';
import { at, usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { hourMarks, useWords } from '../radiation/words';
import { useStill } from '../through/still';
import { Course } from './Course';
import { cloudsOf, COUNTED, DAYS, shift, sunAt, useDay, type Day } from './data';
import { Gauge } from './Gauge';
import { Place, type Moment } from './Place';
import css from './sun.module.css';

const HOUR = 3_600_000;
const value = (values: readonly (number | null)[] | undefined, i: number) => values?.[i] ?? null;

export function Scene() {
  const { t, date } = useWords();
  const [on, choose] = useState<string>(DAYS[0].date);
  const query = useDay(on);
  const reason = DAYS.find((d) => d.date === on);
  return (
    <>
      <p className={shared.lead}>{t('sunPrice.lead')}</p>
      <div className={shared.chips} data-row="" role="group" aria-label={t('sunPrice.which')}>
        {DAYS.map((d) => (
          <button key={d.date} type="button" aria-pressed={d.date === on} onClick={() => choose(d.date)}>
            {date(Date.parse(`${d.date}T12:00Z`))}
          </button>
        ))}
      </div>
      <Answer query={query}>
        {(d) => (
          <>
            <Picker day={d} onDate={choose} />
            {reason && <p className={css.reason}>{t(`sunPrice.why.${reason.key}`)}</p>}
            {d.load.length > 0 && d.load.some((v) => v !== null) ? <DayOf key={d.date} day={d} /> : <p>{t('sunPrice.none')}</p>}
            <Notes day={d} />
          </>
        )}
      </Answer>
    </>
  );
}

function Picker({ day, onDate }: { day: Day; onDate: (v: string) => void }) {
  const { t } = useWords();
  const last = day.last_day ?? day.date;
  const go = (v: string) => v >= day.first_day && v <= last && onDate(v);
  return (
    <div className={power.picker}>
      <button type="button" className={shared.second} disabled={day.date <= day.first_day} onClick={() => go(shift(day.date, -1))}>
        {t('sunPrice.before')}
      </button>
      <input type="date" aria-label={t('sunPrice.date')} value={day.date} min={day.first_day} max={last} onChange={(e) => e.target.value && go(e.target.value)} />
      <button type="button" className={shared.second} disabled={day.date >= last} onClick={() => go(shift(day.date, 1))}>
        {t('sunPrice.after')}
      </button>
    </div>
  );
}

function DayOf({ day }: { day: Day }) {
  const { t, num, clock, date } = useWords();
  const { ref, width } = useWidth();
  const still = useStill();
  const narrow = width > 0 && width < 760;
  const start = Date.parse(day.first);
  const hours = day.load.length;
  const player = usePlayer(hours - 1, 1.1, Math.min(hours - 1, 13));
  const i = Math.round(player.time);
  const moving = still ? i : player.time; // with less motion it goes by whole hours
  const [load, solar, hydro, imports, price] = [day.load, day.kinds.solar, day.kinds.hydro, day.imports, day.price].map((v) => value(v, i));
  const known = day.price.filter((v): v is number => v !== null);
  const mean = known.length ? known.reduce((a, b) => a + b, 0) / known.length : null;
  const ms = start + moving * HOUR;
  // in the middle of each hour, for that is what its mean stands for
  const { height, way } = sunAt(ms + HOUR / 2);
  const light = at(day.kinds.solar ?? [], moving);
  const m: Moment = { ms, height, way, clouds: cloudsOf(day.date, light, height), solar: light ?? 0, hydro: at(day.kinds.hydro ?? [], moving) ?? 0, imports: at(day.imports, moving) ?? 0 };
  const now = start + i * HOUR;
  const mw = (v: number | null | undefined) => (v == null ? '–' : t('sunPrice.mw', { v: num(v) }));
  const share = load != null && solar != null ? t('sunPrice.share', { v: num((Math.max(0, solar) / load) * 100) }) : null;
  const border = imports == null ? t('sunPrice.noImports') : Math.abs(imports) < 5 ? t('sunPrice.even') : t(imports > 0 ? 'sunPrice.in' : 'sunPrice.out', { v: num(Math.abs(imports)) });
  const say = [clock(now), price != null && `${num(price)} ${t('sunPrice.unit')}`, share].filter(Boolean).join(', ');
  const marks = useMemo(() => hourMarks(start, hours, 3, clock), [start, hours, clock]);
  return (
    <div ref={ref}>
      {width > 0 && (
        <div className={css.stage} data-narrow={narrow || undefined}>
          <div className={css.picture} style={{ height: Math.round(width * (narrow ? 0.64 : 0.475)) }}>
            <Place m={m} label={t('sunPrice.pictureLabel', { time: clock(now), solar: mw(solar), hydro: mw(hydro), border })} />
            {!narrow && (
              <>
                <p className={css.sign} data-at="solar">{t('sunPrice.sign.solar')} <b>{mw(solar)}</b></p>
                <p className={css.sign} data-at="hydro">{t('sunPrice.sign.hydro')} <b>{mw(hydro)}</b></p>
                <p className={css.sign} data-at="load">{t('sunPrice.sign.load')} <b>{mw(load)}</b></p>
                <p className={css.sign} data-at="border">{border}</p>
              </>
            )}
          </div>
          <div className={css.over}>
            <section className={css.card} aria-live={player.playing ? 'off' : 'polite'}>
              <p className={css.tag}>{date(now)}</p>
              <h3>{clock(now)}</h3>
              {share && <p>{share}</p>}
              <p>{border}</p>
            </section>
            {known.length > 0 && (
              <section className={css.card}>
                <Gauge price={price ?? null} moving={price == null ? null : at(day.price, moving)} mean={mean} />
              </section>
            )}
          </div>
        </div>
      )}
      <div className={shared.controls}>
        <button type="button" className={shared.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
        <button type="button" className={shared.second} onClick={() => player.start(0)}>
          {t('sunPrice.fromStart')}
        </button>
      </div>
      <Course day={day} time={player.time} onTime={player.choose} marks={marks} say={say} />
      <ul className={css.key}>
        {(['load', 'solar', 'hydro', 'imports'] as const).map((k) => (
          <li key={k} data-kind={k}>
            {t(`sunPrice.key.${k}`)} <strong>{{ load, solar, hydro, imports }[k] == null ? '–' : num({ load, solar, hydro, imports }[k]!)}</strong>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Notes({ day }: { day: Day }) {
  const { t, date } = useWords();
  const me = useMe().data;
  return (
    <>
      <div className={shared.notes}>
        <p>
          {day.last_day && t('sunPrice.until', { day: date(Date.parse(`${day.last_day}T12:00Z`)) })} {t(day.date < COUNTED ? 'sunPrice.countedBefore' : 'sunPrice.counted')}
        </p>
        {me && (
          <p>
            <Link to="/dashboards/power-grid">{t('sunPrice.grid')}</Link>
          </p>
        )}
        <details>
          <summary>{t('sunPrice.more')}</summary>
          {day.left_out > 0 && <p>{t('sunPrice.leftOut', { count: day.left_out })}</p>}
          <p>{t('sunPrice.hourly')}</p>
          <p>{t('sunPrice.drawn')}</p>
          <p>{t('sunPrice.priceAbout')}</p>
        </details>
        <p>{t('sunPrice.priceCredit')}</p>
      </div>
      <Attribution credits={day.attribution} />
    </>
  );
}
