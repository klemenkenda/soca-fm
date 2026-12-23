// One day of electricity: who makes it, what crosses the borders, and whether the country takes or gives.
import { useMemo, useState, type ReactNode } from 'react';

import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { hourMarks, useWords } from '../radiation/words';
import { Band } from './Band';
import { at, balance, COUNTRIES, given, GROUPS, lastStep, shift, useDay, type Day } from './data';
import { PowerMap } from './PowerMap';
import css from './power.module.css';

/** The colour of a plant is that of its kind in the band. */
const colourOf = (kind: string) => GROUPS.find((k) => (k.of as readonly string[]).includes(kind))?.colour ?? GROUPS[6].colour;
/** ELES has had these values since then. */
const EARLIEST = '2023-01-01';

export function Closed() {
  const { t } = useWords();
  return <p className={shared.closed}>{t('power.closed')}</p>;
}

export function Today() {
  const [date, choose] = useState<string>();
  const query = useDay(date);
  return (
    <Answer query={query}>
      {(d) =>
        d.allowed && d.date && d.today ? (
          <DayOf key={d.date} day={d} picker={<Picker date={d.date} last={d.today} first={EARLIEST} onDate={choose} />} />
        ) : (
          <Closed />
        )
      }
    </Answer>
  );
}

export function Picker({ date, first, last, onDate }: { date: string; first: string; last: string; onDate: (v: string) => void }) {
  const { t } = useWords();
  const go = (v: string) => v >= first && v <= last && onDate(v);
  return (
    <div className={css.picker}>
      <button type="button" className={shared.second} disabled={date <= first} onClick={() => go(shift(date, -1))}>
        {t('power.before')}
      </button>
      <input type="date" aria-label={t('power.date')} value={date} min={first} max={last} onChange={(e) => e.target.value && go(e.target.value)} />
      <button type="button" className={shared.second} disabled={date >= last} onClick={() => go(shift(date, 1))}>
        {t('power.after')}
      </button>
    </div>
  );
}

function DayOf({ day, picker }: { day: Day; picker: ReactNode }) {
  const { t, num, clock, date } = useWords();
  const start = Date.parse(day.first!);
  const steps = Math.max(1, day.use.length);
  const end = Math.max(0, lastStep(day));
  const perHour = 3600 / day.step_s;
  // today it opens at the newest value, another day at noon
  const player = usePlayer(end, 4, Math.min(end, day.date === day.today ? end : 12 * perHour));
  const i = Math.min(end, Math.round(player.time));
  const now = start + i * day.step_s * 1000;
  const b = balance(day, i);
  const kinds = useMemo(() => GROUPS.map((k) => ({ ...k, mw: given(day, k.of, i) })), [day, i]);
  const borders = useMemo(() => Object.fromEntries(COUNTRIES.filter((c) => day.borders[c]).map((c) => [c, at(day.borders[c], i)])), [day, i]);
  const plants = useMemo(() => day.plants.map((p) => ({ entity: p.entity_id, now: at(p.mw, i), colour: colourOf(p.kind) })), [day, i]);
  const marks = useMemo(() => hourMarks(start, steps / perHour, 3, clock).map((m) => ({ ...m, at: m.at * perHour })), [start, steps, perHour, clock]);
  const pumping = at(day.pumping, i);
  const net = b.out === null ? null : Math.round(b.out);
  const headline = net === null ? t('power.unknown') : t(Math.abs(net) < 5 ? 'power.even' : net > 0 ? 'power.exports' : 'power.imports', { v: num(Math.abs(net)) });
  const late = day.until.borders ? Date.parse(day.until.borders) < now : Object.keys(day.borders).length > 0;
  return (
    <>
      <p className={shared.lead}>{t('power.lead')}</p>
      {picker}
      <div className={css.scene}>
        <PowerMap borders={borders} plants={plants} label={t('power.mapLabel', { time: clock(now), text: headline })} />
        <section className={css.card} aria-live={player.playing ? 'off' : 'polite'}>
          <p className={css.when}>
            {date(now)}, <b>{clock(now)}</b>
          </p>
          <h3>{headline}</h3>
          {b.how && <p>{t(`power.how.${b.how}`)}</p>}
          <dl>
            <div>
              <dt>{t('power.made')}</dt>
              <dd>{b.made === null ? '–' : t('power.mw', { v: num(b.made) })}</dd>
            </div>
            <div>
              <dt>{t('power.use')}</dt>
              <dd>{b.use === null ? '–' : t('power.mw', { v: num(b.use) })}</dd>
            </div>
            {pumping !== null && pumping >= 1 && (
              <div>
                <dt>{t('power.pumping')}</dt>
                <dd>{t('power.mw', { v: num(pumping) })}</dd>
              </div>
            )}
          </dl>
        </section>
      </div>
      <Legend kinds />
      {late && <p className={css.late}>{day.until.borders ? t('power.bordersUntil', { time: clock(Date.parse(day.until.borders)), day: date(Date.parse(day.until.borders)) }) : t('power.noBorders')}</p>}
      <div className={shared.controls}>
        <button type="button" className={shared.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
      </div>
      <Band day={day} step={player.time} onStep={(v) => player.choose(Math.round(v))} marks={marks} say={`${clock(now)}, ${headline}`} />
      <ul className={css.kinds}>
        {kinds.map((k) => (
          <li key={k.key}>
            <i style={{ background: k.colour }} />
            <span>{t(`power.kind.${k.key}`)}</span> <strong>{k.mw === null ? '–' : num(k.mw)}</strong>
          </li>
        ))}
        <li>
          <i data-line="" />
          <span>{t('power.use')}</span> <strong>{b.use === null ? '–' : num(b.use)}</strong>
        </li>
      </ul>
      <div className={shared.notes}>
        <p>
          <strong>{t('power.measured')}</strong> {t('power.sources')}
        </p>
        <details>
          <summary>{t('power.more')}</summary>
          <p>{t('power.balance')}</p>
          <p>{t('power.grid')}</p>
          <p>{t('power.plants')}</p>
        </details>
      </div>
      <Attribution credits={day.attribution} />
    </>
  );
}

export function Legend({ kinds = false }: { kinds?: boolean }) {
  const { t } = useWords();
  return (
    <ul className={css.legend}>
      <li data-kind="grid">{t('power.legend.grid')}</li>
      {kinds ? (
        <>
          <li data-kind="flow">{t('power.legend.border')}</li>
          <li data-kind="plant">{t('power.legend.plant')}</li>
          <li data-kind="silent">{t('power.legend.silent')}</li>
        </>
      ) : (
        <>
          <li data-kind="flow">{t('power.legend.line')}</li>
          <li data-kind="arrow">{t('power.legend.arrow')}</li>
        </>
      )}
    </ul>
  );
}
