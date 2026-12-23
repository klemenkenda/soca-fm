// A busy day of the past played on the situation board (D-165): 4 August 2023, the floods, in about two minutes. It is
// never to be taken for the live board: a frame and a line that say so stand there the whole time, the clock is the
// clock of that day, and the live board comes back by itself, at once when something grave happens. Only what the
// store holds is shown; nothing is sent, written or sounded.
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useDemoDay, useExposures, useMapRoads, type Alert } from '../../../api/queries';
import { useStill } from '../../../dashboard/through/still';
import { dateFormat, formatNumber } from '../../../format';
import { Mark as Logo } from '../../../shell/Shell';
import { roundPeople } from '../../exposure/choice';
import { HEIGHT, inBox, pathOf, project, WIDTH } from '../../overview/geo';
import board from '../board.module.css';
import { useLive } from '../live';
import { risksNow, strengths, type RowsOf } from '../risks';
import css from './demo.module.css';
import { Rain } from './Rain';
import { between, classOf, counted, DAY_MIN, DAY_S, END_S, labels, LIMIT_MS, minuteAt, NUMBERED, secondAt, totalAt } from './run';
import { useGuard } from './useGuard';

const units = (n: number) => `calc(var(--u) * ${n})`;
const clockOf = (minute: number) => {
  const m = Math.min(DAY_MIN, Math.floor(minute));
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
};
/** The degrees of flood that high water stands for on the live board (`EXTENT`). */
const FLOODS = [
  { risk: 'flood', degree: 'Q10' },
  { risk: 'flood', degree: 'Q100' },
] as const;

export default function Demo({ code, problem, onEnd }: { code: string; problem: string | null; onEnd: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const still = useStill();
  const live = useLive(lang);
  useGuard(live, problem, onEnd);
  const { data: day, isError } = useDemoDay(code);
  const roads = useMapRoads();
  const { base, centres, municipalityAt } = live;

  // ---------------------------------------------------------------- the run
  const [playing, setPlaying] = useState(true);
  const [step, setStep] = useState(0); // steps of the day that are over; one more than there are: the end
  const seconds = useRef(0);
  const minute = useRef(0);
  const count = useMemo(() => (day ? counted(day) : null), [day]);
  const clock = useRef<HTMLTimeElement>(null);
  const number = useRef<HTMLElement>(null);
  const bar = useRef<HTMLInputElement>(null);
  const steps = count?.total.length ?? 0;
  const over = steps > 0 && step > steps;

  /** Writes what runs with every frame straight into the page; the map is drawn again only at a new step. */
  const paint = useCallback(() => {
    if (!day || !count) return;
    const m = minuteAt(seconds.current);
    minute.current = m;
    if (clock.current) clock.current.textContent = clockOf(m);
    if (number.current) number.current.textContent = formatNumber(totalAt(count.total, m, day.step_min), lang);
    if (bar.current) {
      bar.current.value = String(Math.round(m));
      bar.current.setAttribute('aria-valuetext', clockOf(m));
    }
    setStep(m >= DAY_MIN ? count.total.length + 1 : Math.floor(m / day.step_min));
  }, [day, count, lang]);

  useEffect(paint, [paint]);
  useEffect(() => {
    if (!day || !playing) return;
    let last = performance.now();
    let frame = requestAnimationFrame(function run(now) {
      // a screen that was hidden goes on where it was
      seconds.current += Math.min(250, now - last) / 1000;
      last = now;
      paint();
      if (seconds.current >= DAY_S + END_S) onEnd();
      else frame = requestAnimationFrame(run);
    });
    return () => cancelAnimationFrame(frame);
  }, [day, playing, paint, onEnd]);

  // back by itself, also when it was paused and forgotten; without its data there is nothing to show
  useEffect(() => {
    const timer = window.setTimeout(onEnd, LIMIT_MS);
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onEnd();
    window.addEventListener('keydown', key);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('keydown', key);
    };
  }, [onEnd]);
  useEffect(() => {
    if (isError) onEnd();
  }, [isError, onEnd]);

  // ---------------------------------------------------------------- the picture
  const at = Math.min(step, steps) - 1;
  const towns = useMemo(
    () =>
      (day?.places ?? []).flatMap((p) => {
        const centre = p.municipality_id != null ? centres.get(p.municipality_id) : null;
        if (!centre) return [];
        const [x, y] = project(...centre);
        return [{ id: p.municipality_id!, name: p.name ?? '', n: p.counts.reduce((a, c) => a + c[1]!, 0), x, y }];
      }),
    [day, centres],
  );
  const numbers = useMemo(() => labels(towns), [towns]);
  const ground = useMemo(
    () => ({
      country: base?.country ? pathOf(base.country) : '',
      areas: (base?.municipalities ?? []).map((m) => ({ id: m.entity_id, d: pathOf(m.geometry) })),
      rivers: (base?.rivers ?? []).map((r) => ({ id: r.entity_id, d: pathOf(r.geometry) })),
      roads: (roads.data?.roads ?? []).map((r) => ({ kind: r.kind, d: pathOf(r.geometry) })),
    }),
    [base, roads.data],
  );

  // only when the day is over: the mean of a day says that a level was passed, not when
  const exposures = useExposures(FLOODS as unknown as Parameters<typeof useExposures>[0]);
  const atRisk = useMemo(() => {
    const water = (day?.rivers ?? []).map(
      (r) => ({ quantity: r.quantity, lon: r.lon, lat: r.lat, level: r.level === 3 ? 'alarm' : 'warning' }) as Alert,
    );
    const rowsOf: RowsOf = (risk, degree) => exposures.items[FLOODS.findIndex((x) => x.risk === risk && x.degree === degree)];
    return risksNow(rowsOf, strengths(centres, [], water, municipalityAt));
  }, [day, exposures.items, centres, municipalityAt]);
  const risky = new Set(over ? atRisk.map((r) => r.row.municipality_id) : []);
  const rivers = useMemo(() => (day?.rivers ?? []).filter((r) => inBox(r.lon, r.lat)), [day]);
  /** at the end, between the gauges: those with the most interventions */
  const most = useMemo(
    () => between(towns, rivers.map((r) => [...project(r.lon, r.lat), r.level === 3 ? r.name.length : 0])),
    [towns, rivers],
  );

  const date = day ? dateFormat(lang, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${day.day}T00:00Z`)) : '';

  return (
    <main className={`${board.board} ${css.demo}`} style={{ '--ratio': WIDTH / HEIGHT } as CSSProperties} data-demo>
      <h1 className={board.title}>
        <Logo />
        {t('board.title')}
      </h1>
      <p className={css.band} role="status">
        {t('board.demo.band', { date })}
      </p>
      <div className={`${board.clock} ${css.side}`}>
        <div>
          <span className={css.of}>{t('board.demo.clock')}</span>
          <time ref={clock} />
          <span>{date}</span>
        </div>
        <div>
        <strong ref={number} className={css.total} data-testid="demo-total" />
        <span>{t('board.demo.since')}</span>
        {day?.middle_day != null && (
          <span className={css.middle}>
            {t('board.demo.middle', { year: day.day.slice(0, 4), n: formatNumber(day.middle_day, lang, 0) })}
          </span>
        )}
        </div>
      </div>
      <div className={board.map}>
        {/* three pictures on top of each other: what changes is painted again without what does not */}
        <svg className={css.layer} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
          <path className={board.land} d={ground.country} />
          {ground.areas.map(({ id, d }) => {
            const own = count?.of.get(id);
            return <path key={id} className={css.area} data-class={own && at >= 0 ? classOf(own[at]!) : 0} data-risk={risky.has(id) || undefined} d={d} />;
          })}
        </svg>
        <svg className={css.layer} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
          {/* those with new ones light up once and fade */}
          {!still && !over && at >= 0 &&
            ground.areas.map(({ id, d }) => {
              const own = count?.of.get(id);
              const more = own ? own[at]! - (own[at - 1] ?? 0) : 0;
              return more > 0 && <path key={`${id}-${at}`} className={css.flash} data-many={more >= 5 || undefined} d={d} />;
            })}
        </svg>
        <svg className={css.layer} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
          {ground.rivers.map((r) => (
            <path key={r.id} className={board.river} d={r.d} />
          ))}
          {ground.roads.map((r) => (
            <path key={r.kind} className={board.road} data-kind={r.kind} d={r.d} />
          ))}
          <path className={board.edge} d={ground.country} />
        </svg>
        {day && !over && <Rain rain={day.rain} minute={minute} still={still} />}
        {!over &&
          numbers.map((l) => {
            const n = at >= 0 ? (count!.of.get(l.id)?.[at] ?? 0) : 0;
            return (
              n >= NUMBERED && (
                <span key={l.id} className={css.label} style={{ left: units(l.x), top: units(l.y) }}>
                  {l.named && <span>{l.name}</span>}
                  <b>{formatNumber(n, lang)}</b>
                </span>
              )
            );
          })}
        {over &&
          [...rivers].reverse().map((r) => {
            const [x, y] = project(r.lon, r.lat);
            return (
              <span key={r.entity_id} className={css.gauge} data-level={r.level} style={{ left: units(x), top: units(y) }}>
                <i>{r.level}</i>
                {r.level === 3 && <span>{r.name}</span>}
              </span>
            );
          })}
        {over &&
          most.map((l) => (
            <span key={l.id} className={css.label} style={{ left: units(l.x), top: units(l.y) }}>
              <span>
                {l.name} <b>{formatNumber(l.n, lang)}</b>
              </span>
            </span>
          ))}
      </div>
      {over && day && (
        <section className={css.end}>
          <h2>{t('board.demo.end')}</h2>
          <p>
            <i className={css.sign} /> {t('board.demo.rivers', { count: day.rivers.length })}
          </p>
          {atRisk.length > 0 && (
            <>
              <p>
                <i className={css.sign} data-of="risk" /> {t('board.demo.risk')}
              </p>
              <p>
                <b>{t('board.demo.notHit')}</b>
              </p>
              <ul>
                {atRisk.map((r) => (
                  <li key={r.row.municipality_id}>
                    {r.row.municipality}: {formatNumber(roundPeople(r.row.people!), lang)}
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className={css.after}>{t('board.demo.afterwards')}</p>
        </section>
      )}
      <div className={css.controls}>
        <button type="button" onClick={() => setPlaying(!playing)}>
          {t(playing ? 'board.demo.pause' : 'board.demo.play')}
        </button>
        <input
          ref={bar}
          type="range"
          min={0}
          max={DAY_MIN}
          step={10}
          defaultValue={0}
          aria-label={t('board.demo.time')}
          onInput={(e) => {
            seconds.current = secondAt(Number(e.currentTarget.value));
            paint();
          }}
        />
        <button type="button" className={css.back} onClick={onEnd}>
          {t('board.demo.back')}
        </button>
      </div>
      <details className={css.about}>
        <summary>{t('board.demo.about')}</summary>
        <p>{t('board.demo.what', { stations: day?.rain.length ?? 0 })}</p>
        <p>{t('board.demo.levels')}</p>
        <p>{t('board.demo.missing')}</p>
        <p>
          {[...new Set((day?.attribution ?? []).map((c) => c.attribution))].join('; ')}. <Link to="/licences">{t('board.licences')}</Link>
        </p>
      </details>
    </main>
  );
}
