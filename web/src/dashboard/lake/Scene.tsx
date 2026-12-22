// The lake itself: its floor as it lies between the hills, filling and emptying with the slider below it.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router';

import { Attribution } from '../../components/Attribution';
import board from '../dashboard.module.css';
import { useWidth } from '../buoy/parts';
import { choose, presets, useChosen, yearsOn, type Lake, type Moment } from './data';
import { cast, paint, useFloor, type View, type Water } from './floor';
import css from './lake.module.css';
import { Timeline } from './Timeline';
import { useWords } from './words';

/** Days a second while it plays. */
const SPEEDS = [7, 30, 120];
/** Days a second from today on: slow enough to see each day of the forecast. */
const AHEAD = 1;

export const waterOf = (lake: Lake, level: number | null, between?: [number, number] | null): Water => ({
  level,
  between,
  certain: lake.raw.outline_from_cm,
  share: Math.min(1, (lake.areaAt(level)?.area ?? 0) / (lake.areaAt(lake.raw.outline_from_cm)?.area || 1)),
});

function useStill() {
  const [still, set] = useState(() => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false);
  useEffect(() => {
    const q = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    if (!q?.addEventListener) return;
    const hear = () => set(q.matches);
    q.addEventListener('change', hear);
    return () => q.removeEventListener('change', hear);
  }, []);
  return still;
}

/** The floor on a canvas. A jump to another day is a short rise or fall; in play every day is drawn as it is. */
function Water3D({ lake, moment, width, height, narrow, still }: { lake: Lake; moment: Moment; width: number; height: number; narrow: boolean; still: boolean }) {
  const floor = useFloor();
  const ref = useRef<HTMLCanvasElement>(null);
  const shown = useRef<number | null>(null);
  const end = useRef(0);
  const dense = Math.min(1.5, window.devicePixelRatio || 1);
  const [w, h] = [Math.round(width * dense), Math.round(height * dense)];
  const view = useMemo(
    (): View =>
      narrow
        ? { width: w, height: h, x: 0.525, y: 0.68, scale: 10_500 / w, turn: 42, flat: 0.66, depth: 60_000 }
        : { width: w, height: h, x: 0.525, y: 0.71, scale: 10_700 / w, turn: 42, flat: 0.46, depth: 30_000 },
    [w, h, narrow],
  );
  const points = useMemo(() => (floor && w > 0 ? cast(floor, view) : null), [floor, view, w]);
  const { level, between } = moment;
  // Drawn with the words of the same day, before the browser shows either. Where the water moves, one movement goes on
  // from day to day: a new day only gives it a new end. (One that began anew with every day would never leave its start.)
  const draw = useRef<(v: number | null) => void>(() => {});
  const frame = useRef(0);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext('2d');
    if (!ctx || !points) return;
    draw.current = (v) => {
      shown.current = v;
      paint(ctx, points, waterOf(lake, v, v === level ? between : null));
    };
    const from = shown.current;
    if (still || from === null || level === null || (!frame.current && Math.abs(from - level) < 12)) {
      cancelAnimationFrame(frame.current);
      frame.current = 0;
      return draw.current(level);
    }
    end.current = level;
    if (frame.current) return;
    let last = performance.now();
    const step = (now: number) => {
      const v = end.current + (shown.current! - end.current) * Math.exp(-Math.max(0, now - last) / 110);
      last = now;
      const there = Math.abs(v - end.current) < 1;
      frame.current = there ? 0 : requestAnimationFrame(step);
      draw.current(there ? end.current : v);
    };
    frame.current = requestAnimationFrame(step);
  }, [points, lake, level, between, still]);
  useEffect(
    () => () => {
      cancelAnimationFrame(frame.current);
      frame.current = 0;
    },
    [],
  );
  return <canvas ref={ref} width={w} height={h} className={css.floor} aria-hidden="true" />;
}

/** Firs in rows, the nearer the larger; none where the lake is. */
const TREES = Array.from({ length: 170 }, (_, i) => {
  const r = (k: number) => Math.abs(Math.sin(i * 12.9898 + k * 78.233) * 43758.5453) % 1;
  const far = i % 5 !== 0;
  const y = far ? 240 + r(1) ** 2 * 44 : 290 + r(1) * 90;
  const x = far ? r(2) * 1200 : (i % 2 ? 0 : 1050) + r(2) * 150;
  return { x, y, s: 4.5 + (y - 236) * 0.07, dark: r(3) };
}).sort((a, b) => a.y - b.y);

/** Hills, reeds and birds: scenery, and said to be so under the drawing. */
function Land({ part }: { part: 'behind' | 'before' }) {
  if (part === 'behind')
    return (
      <svg className={css.land} viewBox="0 0 1200 600" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id="lake-sky" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#8fbfe6" />
            <stop offset="1" stopColor="#e9f1f2" />
          </linearGradient>
          <linearGradient id="lake-ground" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#7d9a72" />
            <stop offset="0.5" stopColor="#86a066" />
            <stop offset="1" stopColor="#5f7f4c" />
          </linearGradient>
        </defs>
        <rect width="1200" height="260" fill="url(#lake-sky)" />
        <path d="M0 196C130 150 210 168 330 138S520 92 640 74s170 46 280 58 190-20 280 18V260H0Z" fill="#a9bfc9" />
        <path d="M0 214C120 190 240 204 380 178s230-46 360-34 210 40 460 26V270H0Z" fill="#7f9c94" />
        <path d="M0 232C200 214 330 226 520 212s330-10 680 6V290H0Z" fill="#5d8268" />
        <path d="M0 238C300 226 800 226 1200 238V600H0Z" fill="url(#lake-ground)" />
        {TREES.map((tree, i) => (
          <path key={i} d={`M${tree.x} ${tree.y - tree.s * 2.4}l${tree.s} ${tree.s * 2.4}h${-2 * tree.s}Z`} fill={`color-mix(in srgb, #2f5a3c ${40 + tree.dark * 50}%, #5d8268)`} />
        ))}
      </svg>
    );
  return (
    <svg className={css.land} viewBox="0 0 1200 600" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
      <g className={css.birds} fill="none" stroke="#2c3e4a" strokeWidth="2.2" strokeLinecap="round">
        <path d="M560 118q8-9 15 0q8-9 15 0" />
        <path d="M604 134q7-8 13 0q7-8 13 0" />
        <path d="M530 140q6-7 11 0q6-7 11 0" />
      </g>
      <g stroke="#3d5a34" strokeWidth="3" strokeLinecap="round" fill="none">
        {[18, 34, 47, 66, 82, 101, 1098, 1117, 1131, 1150, 1167, 1184].map((x, i) => (
          <g key={x} className={css.reed} style={{ animationDelay: `${-i * 0.7}s` }}>
            <path d={`M${x} 604q${i % 2 ? 4 : -4} ${-34 - (i % 4) * 8} ${i % 2 ? 9 : -7} ${-70 - (i % 5) * 9}`} />
            <path d={`M${x + (i % 2 ? 9 : -7)} ${534 - (i % 5) * 9}v-17`} stroke="#6b4a2b" strokeWidth="7" />
          </g>
        ))}
      </g>
    </svg>
  );
}

const Sign = ({ pause }: { pause: boolean }) => (
  <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
    <path d={pause ? 'M5 3h4v14H5zM11 3h4v14h-4z' : 'M5 2.500 17 10 5 17.500z'} fill="currentColor" />
  </svg>
);

export function Scene({ lake }: { lake: Lake }) {
  const { t, lang, day, num, size, say, compare } = useWords(lake);
  const { ref, width } = useWidth();
  const narrow = width > 0 && width < 760;
  const height = narrow ? Math.round(width * 0.92) : Math.min(620, Math.round(width * 0.52));
  const index = useChosen(lake);
  const m = lake.at(index);
  const still = useStill();
  const [playing, setPlaying] = useState<'years' | 'ahead' | null>(null);
  const [speed, setSpeed] = useState(SPEEDS[1]!);
  const marks = useMemo(() => presets(lake), [lake]);
  // the next page begins with today again
  useEffect(() => () => choose(null), []);

  // years without a level go by faster: there is nothing to see in them, but they are not left out
  const now = useRef(index);
  useEffect(() => {
    now.current = index;
  }, [index]);
  useEffect(() => {
    if (!playing) return;
    let [frame, last, rest] = [0, performance.now(), 0];
    const step = (time: number) => {
      const i = now.current;
      rest += (Math.min(100, time - last) / 1000) * (i >= lake.today ? AHEAD : speed * (lake.level(i) === null ? 6 : 1));
      last = time;
      let by = Math.floor(rest);
      if (by > 0) {
        rest -= by;
        // nothing of today is left over for the days ahead
        if (i < lake.today && i + by >= lake.today) [by, rest] = [lake.today - i, 0];
        now.current = Math.min(lake.end, i + by);
        choose(now.current);
      }
      if (i + by >= lake.end) setPlaying(null);
      else frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, speed, lake]);
  const go = (i: number | null) => {
    setPlaying(null);
    choose(i);
  };
  const play = () => {
    // from today there is little or nowhere to go, and the year before was not published: it shows how the flood came
    if (playing !== 'years' && index >= lake.today) choose(Math.max(0, marks.flood - 180));
    setPlaying(playing === 'years' ? null : 'years');
  };
  const playAhead = () => {
    // from today on, or on from where it was stopped
    if (playing !== 'ahead' && (index <= lake.today || index >= lake.end)) choose(null);
    setPlaying(playing === 'ahead' ? null : 'ahead');
  };

  const month = m.date.getUTCMonth() + 1;
  const loose = m.level !== null && m.level < lake.raw.outline_from_cm;
  return (
    <div ref={ref}>
      {width > 0 && (
        <>
          <div className={css.scene} data-narrow={narrow || undefined}>
            <div className={css.picture} style={{ height }}>
              <Land part="behind" />
              <Water3D lake={lake} moment={m} width={width} height={height} narrow={narrow} still={still || playing !== null} />
              <Land part="before" />
              {m.level === null && <p className={css.unknown}>{t('lake.noLevel')}</p>}
              {m.kind === 'future' && (
                <p className={css.ahead}>
                  <strong>{t('lake.aheadSign', { count: index - lake.today })}</strong>
                  {index > lake.rainEnds && <span>{t('lake.rainShort')}</span>}
                </p>
              )}
            </div>
            <div className={css.cards} aria-live={playing ? 'off' : 'polite'}>
              <section className={css.card} data-kind={m.kind}>
                <p className={css.tag}>{t(m.level === null ? 'lake.kind.none' : `lake.kind.${m.kind}`)}</p>
                <h3 className={css.day}>{day(m.date)}</h3>
                {m.level !== null && (
                  <p>
                    {t('lake.level')}{' '}
                    <span className={css.whole}>
                      <strong>{t('lake.cm', { v: num(m.level, 0) })}</strong>
                      {m.between && ` (${num(m.between[0], 0)}–${num(m.between[1], 0)})`}
                    </span>
                  </p>
                )}
                {m.kind === 'today' && lake.raw.ts && (
                  <p className={css.small}>
                    {t('lake.readAt', { time: new Intl.DateTimeFormat(lang === 'sl' ? 'sl-SI' : 'en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Ljubljana' }).format(new Date(lake.raw.ts)) })}
                  </p>
                )}
              </section>
              {m.level !== null && (
                <section className={css.card}>
                  <p className={css.tag}>{t('lake.areaTitle')}</p>
                  {m.area ? (
                    <>
                      <p className={css.area}>{size(m.area.area)}</p>
                      <p>{t('lake.range', { low: num(m.area.low), high: size(m.area.high) })}</p>
                      <p>{compare(m.area.area)}</p>
                    </>
                  ) : (
                    <p>{t(m.kind === 'future' ? 'lake.tooHighAhead' : 'lake.tooHigh', { top: lake.raw.top_cm })}</p>
                  )}
                </section>
              )}
            </div>
          </div>

          <div className={css.controls}>
            <button type="button" className={css.play} onClick={play} aria-pressed={playing === 'years'}>
              <Sign pause={playing === 'years'} />
              {t(playing === 'years' ? 'lake.pause' : 'lake.play')}
            </button>
            {lake.end > lake.today && (
              <button type="button" className={css.play} data-ahead onClick={playAhead} aria-pressed={playing === 'ahead'}>
                <Sign pause={playing === 'ahead'} />
                {t(playing === 'ahead' ? 'lake.pause' : 'lake.playAhead')}
              </button>
            )}
            <div className={board.segment} role="group" aria-label={t('lake.speed')}>
              {SPEEDS.map((s) => (
                <button key={s} type="button" aria-pressed={speed === s} onClick={() => setSpeed(s)}>
                  {t(`lake.speeds.${s}`)}
                </button>
              ))}
            </div>
            <div className={css.steps} role="group" aria-label={t('lake.step')}>
              <button type="button" onClick={() => go(yearsOn(lake, index, -1))}>{t('lake.yearBack')}</button>
              <button type="button" onClick={() => go(Math.max(0, index - 1))}>{t('lake.dayBack')}</button>
              <button type="button" onClick={() => go(Math.min(lake.end, index + 1))}>{t('lake.dayOn')}</button>
              <button type="button" onClick={() => go(yearsOn(lake, index, 1))}>{t('lake.yearOn')}</button>
            </div>
          </div>

          <Timeline lake={lake} index={index} onChoose={go} say={say} />

          <div className={css.presets}>
            <button type="button" onClick={() => go(null)} aria-pressed={index === lake.today}>{t('lake.preset.today')}</button>
            <button type="button" onClick={() => go(marks.flood)} aria-pressed={index === marks.flood}>
              {t('lake.preset.flood', { day: day(lake.date(marks.flood)) })}
            </button>
            <button type="button" onClick={() => go(marks.dry)} aria-pressed={index === marks.dry}>
              {t('lake.preset.dry', { year: lake.date(marks.dry).getUTCFullYear(), n: marks.dryDays })}
            </button>
            {lake.end > lake.today && (
              <button type="button" onClick={() => go(lake.end)} aria-pressed={index === lake.end}>
                {t('lake.preset.ahead', { n: lake.end - lake.today })}
              </button>
            )}
          </div>

          <div className={css.notes}>
            <p>
              <strong>{t('lake.calculated')}</strong>
              {!loose && m.level !== null && ` ${t('lake.tooSmall')}`}
              {lake.raw.entity_id != null && (
                <>
                  {' '}
                  <Link to={`/entities/${lake.raw.entity_id}`}>{t('lake.more')}</Link>
                </>
              )}
            </p>
            {m.kind === 'future' && (
              <p>
                {t('lake.aheadNote')} {index > lake.rainEnds && <strong>{t('lake.rainNote', { n: lake.raw.forecast!.rain_days })}</strong>}
              </p>
            )}
            {loose && <p>{t('lake.loose', { from: lake.raw.outline_from_cm })}</p>}
            <details>
              <summary>{t('lake.about')}</summary>
              <p>{t('waterToday.other')}</p>
              {m.level !== null && month >= 5 && month <= 9 && <p>{t('waterToday.summer')}</p>}
              {lake.end === lake.today && <p>{t('lake.noForecast')}</p>}
              <p>{t('lake.sceneNote')}</p>
            </details>
          </div>
          <Attribution credits={lake.raw.attribution ?? []} />
        </>
      )}
    </div>
  );
}
