// The pictures that go with the lake: the chosen date in other years, the usual year, and all years at a glance.
import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react';

import { Key, Plot, Table, dateName, line, monthName, useWidth } from '../buoy/parts';
import { choose, sameDay, slotOf, useChosen, usualYear, type Lake } from './data';
import { cast, paint, useFloor, type Cast } from './floor';
import css from './lake.module.css';
import { waterOf } from './Scene';
import { useWords } from './words';

const SMALL = { width: 132, height: 126 };

function Small({ lake, points, index }: { lake: Lake; points: Cast | null; index: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const { level, between } = lake.at(index);
  useEffect(() => {
    const ctx = ref.current?.getContext('2d');
    if (ctx && points) paint(ctx, points, waterOf(lake, level, between));
  }, [lake, points, level, between]);
  return <canvas ref={ref} {...SMALL} aria-hidden="true" />;
}

export function SameDay({ lake }: { lake: Lake }) {
  const { t, lang, size, say } = useWords(lake);
  const index = useChosen(lake);
  const floor = useFloor();
  const points = useMemo(() => (floor ? cast(floor, { ...SMALL, x: 0.5, y: 0.5, scale: 8300 / SMALL.width, turn: 0, flat: 1, depth: Infinity }) : null), [floor]);
  const days = [index, ...sameDay(lake, index, 11)].sort((a, b) => b - a);
  return (
    <>
      <p className={css.read}>{t('lake.sameDay', { date: dateName(slotOf(lake.date(index)), lang) })}</p>
      <ul className={css.years}>
        {days.map((i) => {
          const m = lake.at(i);
          return (
            <li key={i}>
              <button type="button" aria-pressed={i === index} aria-label={say(m)} onClick={() => choose(i === lake.today ? null : i)}>
                <Small lake={lake} points={points} index={i} />
                <strong>{m.date.getUTCFullYear()}</strong>
                <span>{m.area ? size(m.area.area) : t(m.level === null ? 'lake.noLevelShort' : 'lake.tooHighShort', { top: lake.raw.top_cm })}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </>
  );
}

const H = 380;
const [LEFT, RIGHT, UP, DOWN] = [44, 10, 12, 28];

export function Year({ lake }: { lake: Lake }) {
  const { t, lang, num, size, say } = useWords(lake);
  const index = useChosen(lake);
  const usual = useMemo(() => usualYear(lake), [lake]);
  const year = lake.date(index).getUTCFullYear();
  const start = lake.indexOf(Date.UTC(year, 0, 1));
  const leap = lake.indexOf(Date.UTC(year, 11, 31)) - start === 365;
  // the picture has 366 places; a year without 29 February leaves that one empty
  const dayOf = (slot: number) => (leap ? start + slot : slot === 59 ? null : start + slot - (slot > 59 ? 1 : 0));
  const levelAt = (slot: number) => {
    const i = dayOf(slot);
    return i === null || i < 0 || i > lake.end ? null : lake.level(i);
  };
  const top = 520;
  const y = (v: number) => UP + (1 - Math.min(top, v) / top) * (H - UP - DOWN);
  const middles = usual.flatMap((u, slot) => (u ? [{ slot, v: u.middle }] : []));
  const [full, empty] = [middles.reduce((a, b) => (b.v > a.v ? b : a), middles[0]!), middles.reduce((a, b) => (b.v < a.v ? b : a), middles[0]!)];
  // from today on it is a forecast, and drawn as one
  const ahead = Array.from({ length: lake.end - lake.today + 1 }, (_, k) => lake.at(lake.today + k)).filter((m) => m.level !== null && m.date.getUTCFullYear() === year);
  return (
    <>
      <Plot
        height={H}
        n={366}
        left={LEFT}
        right={RIGHT}
        label={t('lake.yearLabel', { year })}
        read={(slot) => {
          if (slot === null)
            return (
              <p className={css.read}>
                {t('lake.usualSays', { full: dateName(full.slot, lang), fullArea: size(lake.areaAt(full.v)?.area ?? 0), empty: dateName(empty.slot, lang), emptyArea: size(lake.areaAt(empty.v)?.area ?? 0) })}
              </p>
            );
          const [i, u] = [dayOf(slot), usual[slot]];
          return (
            <p className={css.read}>
              {i !== null && i >= 0 && i <= lake.end ? `${say(lake.at(i))}. ` : `${dateName(slot, lang)}. `}
              {u && t('lake.usually', { low: num(u.low, 0), middle: num(u.middle, 0), high: num(u.high, 0) })}
            </p>
          );
        }}
      >
        {(width, at) => {
          const x = (slot: number) => LEFT + ((slot + 0.5) / 366) * (width - LEFT - RIGHT);
          const band = usual.flatMap((u, s) => (u ? [`${x(s).toFixed(1)} ${y(u.high).toFixed(1)}`] : []));
          const back = usual.flatMap((u, s) => (u ? [`${x(s).toFixed(1)} ${y(u.low).toFixed(1)}`] : [])).reverse();
          const marked = at ?? (lake.date(index).getUTCFullYear() === year ? slotOf(lake.date(index)) : null);
          const value = marked === null ? null : levelAt(marked);
          return (
            <>
              {[0, 100, 200, 300, 400, 500].map((v) => (
                <g key={v}>
                  <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
                  <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                    {v}
                  </text>
                </g>
              ))}
              {Array.from({ length: 12 }, (_, m) => (m % (width < 460 ? 2 : 1) === 0 ? (
                <text key={m} x={x(slotOf(new Date(Date.UTC(2024, m, 15))))} y={H - 8} textAnchor="middle">
                  {monthName(m, lang)}
                </text>
              ) : null))}
              <path d={`M${[...band, ...back].join('L')}Z`} className={css.usual} />
              <path d={line(usual.map((u, s) => (u ? [x(s), y(u.middle)] : null)))} className={css.median} />
              <path d={line(Array.from({ length: 366 }, (_, s) => (s === 59 && !leap ? 'skip' : (dayOf(s) ?? 0) > lake.today ? null : levelAt(s))).flatMap((v, s) => (v === 'skip' ? [] : [v === null ? null : ([x(s), y(v)] as [number, number])])))} className={css.thisYear} />
              {ahead.length > 1 && (
                <>
                  <path
                    className={css.fan}
                    d={`M${[...ahead.map((m) => [m, m.between?.[1] ?? m.level!] as const), ...[...ahead].reverse().map((m) => [m, m.between?.[0] ?? m.level!] as const)].map(([m, v]) => `${x(slotOf(m.date))} ${y(v)}`).join('L')}Z`}
                  />
                  <path className={css.middle} d={line(ahead.map((m) => [x(slotOf(m.date)), y(m.level!)]))} />
                </>
              )}
              {marked !== null && <path d={`M${x(marked)} ${UP}V${H - DOWN}`} className={css.cursor} />}
              {marked !== null && value !== null && <circle cx={x(marked)} cy={y(value)} r="5" className={css.dot} />}
            </>
          );
        }}
      </Plot>
      <Key
        items={[
          { name: String(year), colour: 'var(--field-weather)', kind: 'line' },
          { name: t('lake.median'), colour: 'var(--muted)', kind: 'line' },
          { name: t('lake.eightOfTen'), colour: 'color-mix(in srgb, var(--field-water) 24%, var(--panel))' },
          ...(ahead.length > 1 ? [{ name: t('lake.forecast'), colour: 'color-mix(in srgb, var(--field-mobility) 50%, var(--panel))' }] : []),
        ]}
      />
      <p className={css.small}>{t('lake.yearNote')}</p>
      <Table
        head={[t('lake.month'), t('lake.usualLevel'), t('lake.usualArea')]}
        rows={Array.from({ length: 12 }, (_, m) => {
          const u = usual[slotOf(new Date(Date.UTC(2024, m, 15)))];
          return [dateName(slotOf(new Date(Date.UTC(2024, m, 15))), lang), u ? `${num(u.middle, 0)} cm` : '', u ? size(lake.areaAt(u.middle)?.area ?? 0) : ''];
        })}
      />
    </>
  );
}

/** The forecast, and beside it what the lake did in earlier years from a similar level: these are no forecast, and look so. */
export function Weeks({ lake }: { lake: Lake }) {
  const { t, day, num, size } = useWords(lake);
  const { courses, today } = lake;
  const ahead = Array.from({ length: lake.end - today + 1 }, (_, k) => lake.at(today + k));
  const n = Math.max(ahead.length, ...courses.map((c) => c.from + c.levels.length - today));
  const height = 300;
  const top = 100 * Math.ceil(Math.max(300, ...ahead.map((m) => m.between?.[1] ?? m.level ?? 0), ...courses.flatMap((c) => c.levels.map((v) => v ?? 0))) / 100);
  const y = (v: number) => UP + (1 - v / top) * (height - UP - DOWN);
  /** The levels of the earlier years on a day, the lowest first. */
  const then = (step: number) => courses.flatMap((c) => c.levels[today + step - c.from] ?? []).sort((a, b) => a - b);
  if (n < 2) return <p className={css.read}>{t('lake.weeks.nothing')}</p>;
  return (
    <>
      <Plot
        height={height}
        n={n}
        left={LEFT}
        right={RIGHT}
        label={t('lake.weeks.label')}
        read={(step) => {
          const k = step ?? ahead.length - 1;
          const m = ahead[k];
          const levels = then(k);
          return (
            <p className={css.read}>
              {`${day(lake.date(today + k))}: `}
              {m?.kind === 'future' && t('lake.weeks.expected', { middle: num(m.level!, 0), low: num(m.between![0], 0), high: num(m.between![1], 0) })}
              {m?.kind === 'today' && m.level !== null && t('lake.levelIs', { level: num(m.level, 0) })}
              {levels.length > 0 && ` ${t('lake.weeks.then', { count: levels.length, low: num(levels[0]!, 0), high: num(levels.at(-1)!, 0) })}`}
            </p>
          );
        }}
      >
        {(width, at) => {
          const x = (step: number) => LEFT + ((step + 0.5) / n) * (width - LEFT - RIGHT);
          const [upper, lower] = [1, 0].map((e) => ahead.map((m, k) => (m.level === null ? null : `${x(k).toFixed(1)} ${y(m.between?.[e] ?? m.level).toFixed(1)}`)).filter(Boolean));
          return (
            <>
              {Array.from({ length: top / 100 + 1 }, (_, k) => k * 100).map((v) => (
                <g key={v}>
                  <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
                  <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                    {v}
                  </text>
                </g>
              ))}
              {Array.from({ length: Math.ceil(n / (width < 460 ? 20 : 10)) }, (_, k) => k * (width < 460 ? 20 : 10)).map((step) => (
                <text key={step} x={x(step)} y={height - 8} textAnchor={!step ? 'start' : x(step) > width - 40 ? 'end' : 'middle'}>
                  {step ? t('lake.daysOn', { n: step }) : t('lake.preset.today')}
                </text>
              ))}
              {courses.map((c) => (
                <path key={c.year} className={css.course} d={line([...(ahead[0]!.level === null ? [] : [[x(0), y(ahead[0]!.level)] as [number, number]]), ...c.levels.flatMap((v, k) => (c.from + k <= today ? [] : [v == null ? null : ([x(c.from + k - today), y(v)] as [number, number])]))])} />
              ))}
              {ahead.length > 1 && (
                <>
                  <path className={css.fan} d={`M${[...upper!, ...[...lower!].reverse()].join('L')}Z`} />
                  <path className={css.middle} d={line(ahead.map((m, k) => (m.level === null ? null : [x(k), y(m.level)])))} />
                </>
              )}
              {at !== null && <path d={`M${x(at)} ${UP}V${height - DOWN}`} className={css.cursor} />}
            </>
          );
        }}
      </Plot>
      <Key
        items={[
          ...(ahead.length > 1 ? [{ name: t('lake.forecast'), colour: 'color-mix(in srgb, var(--field-mobility) 50%, var(--panel))' }] : []),
          ...(courses.length ? [{ name: t('lake.weeks.courses'), colour: 'var(--field-water)', kind: 'line' as const }] : []),
        ]}
      />
      <div className={css.notes}>
        {ahead.length > 1 ? <p>{t('lake.rainNote', { n: lake.raw.forecast!.rain_days })}</p> : <p>{t('lake.noForecast')}</p>}
        {courses.length > 0 && <p>{t('lake.weeks.how', { count: courses.length })}</p>}
      </div>
      <Table
        head={[t('lake.weeks.day'), t('lake.weeks.levelAhead'), t('lake.weeks.areaAhead'), t('lake.weeks.levelThen')]}
        rows={Array.from({ length: n - 1 }, (_, k) => k + 1)
          .filter((k) => k < ahead.length || k % 5 === 0)
          .map((k) => {
            const [m, levels] = [ahead[k], then(k)];
            return [
              day(lake.date(today + k)),
              m?.between ? `${num(m.level!, 0)} (${num(m.between[0], 0)}–${num(m.between[1], 0)}) cm` : '',
              m?.area ? `${size(m.area.area)} (${num(m.area.low)}–${num(m.area.high)})` : '',
              levels.length ? `${num(levels[0]!, 0)}–${num(levels.at(-1)!, 0)} cm` : '',
            ];
          })}
      />
    </>
  );
}

/** Steps of the area, in km²; the last colour is for levels above the highest seen from space. */
const STEPS = [1, 4, 8, 12, 15];

export function Years({ lake }: { lake: Lake }) {
  const { t, lang, say, num } = useWords(lake);
  const index = useChosen(lake);
  const { ref, width } = useWidth();
  const canvas = useRef<HTMLCanvasElement>(null);
  const [over, setOver] = useState<number | null>(null);
  const [firstYear, lastYear] = [lake.date(0).getUTCFullYear(), lake.date(lake.today).getUTCFullYear()];
  const rows = lastYear - firstYear + 1;
  const row = 5;
  const inner = Math.max(1, width - LEFT - RIGHT);
  const height = rows * row;
  useEffect(() => {
    const el = canvas.current;
    const ctx = el?.getContext('2d');
    if (!el || !ctx) return;
    const draw = () => {
      const style = getComputedStyle(el);
      const colours = ['--lake-dry', '--seq-1', '--seq-2', '--seq-3', '--seq-4', '--seq-5', '--lake-over'].map((c) => style.getPropertyValue(c).trim());
      ctx.clearRect(0, 0, 366, rows);
      lake.raw.levels.forEach((v, i) => {
        if (v == null) return;
        const a = lake.areaAt(v);
        const d = lake.date(i);
        ctx.fillStyle = colours[a ? STEPS.filter((s) => a.area >= s).length : 6]!;
        const slot = slotOf(d);
        // a year without 29 February: the day before is drawn twice as wide, so that no line stands empty
        const wide = slot === 58 && lake.date(i + 1).getUTCMonth() === 2 ? 2 : 1;
        ctx.fillRect(slot, d.getUTCFullYear() - firstYear, wide, 1);
      });
    };
    draw();
    // the colours change with the theme
    if (typeof MutationObserver === 'undefined') return;
    const theme = new MutationObserver(draw);
    theme.observe(document.documentElement, { attributes: true });
    return () => theme.disconnect();
  }, [lake, rows, firstYear, width]);
  const dayAt = (e: PointerEvent) => {
    const box = e.currentTarget.getBoundingClientRect();
    const slot = Math.min(365, Math.max(0, Math.floor(((e.clientX - box.left) / box.width) * 366)));
    const year = firstYear + Math.min(rows - 1, Math.max(0, Math.floor(((e.clientY - box.top) / box.height) * rows)));
    const d = new Date(Date.UTC(2024, 0, 1 + slot));
    const i = lake.indexOf(Date.UTC(year, d.getUTCMonth(), d.getUTCDate()));
    return i < 0 || i > lake.today ? null : i;
  };
  const chosen = lake.date(Math.min(index, lake.today));
  const colour = (n: number) => `var(${['--lake-dry', '--seq-1', '--seq-2', '--seq-3', '--seq-4', '--seq-5', '--lake-over'][n]})`;
  const table = useMemo(() => {
    const by = new Map<number, { n: number; dry: number; full: number }>();
    lake.raw.levels.forEach((v, i) => {
      if (v == null) return;
      const year = lake.date(i).getUTCFullYear();
      const sum = by.get(year) ?? { n: 0, dry: 0, full: 0 };
      const a = lake.areaAt(v);
      sum.n++;
      if (a && a.area < 1) sum.dry++;
      if (!a || a.area >= 15) sum.full++;
      by.set(year, sum);
    });
    return [...by].reverse();
  }, [lake]);
  return (
    <div ref={ref} className={css.all}>
      <p className={css.read} aria-live="polite">{over === null ? t('lake.yearsSays') : say(lake.at(over))}</p>
      {width > 0 && (
        <div className={css.barcode} style={{ paddingLeft: LEFT, paddingRight: RIGHT }}>
          <canvas
            ref={canvas}
            width={366}
            height={rows}
            style={{ width: inner, height }}
            role="img"
            aria-label={t('lake.yearsLabel', { from: firstYear, to: lastYear })}
            onPointerMove={(e) => setOver(dayAt(e))}
            onPointerLeave={() => setOver(null)}
            onClick={(e) => {
              const i = dayAt(e as unknown as PointerEvent);
              if (i !== null) choose(i);
            }}
          />
          <svg className={css.over} width={width} height={height + 24} aria-hidden="true">
            {Array.from({ length: rows }, (_, k) => firstYear + k).filter((v) => v % 10 === 0).map((v) => (
              <text key={v} x={LEFT - 6} y={(v - firstYear + 0.5) * row + 4} textAnchor="end">
                {v}
              </text>
            ))}
            {Array.from({ length: 12 }, (_, m) => (m % (width < 460 ? 2 : 1) === 0 ? (
              <text key={m} x={LEFT + (slotOf(new Date(Date.UTC(2024, m, 15))) / 366) * inner} y={height + 17} textAnchor="middle">
                {monthName(m, lang)}
              </text>
            ) : null))}
            <rect
              className={css.here}
              x={LEFT + (slotOf(chosen) / 366) * inner - 4}
              y={(chosen.getUTCFullYear() - firstYear) * row - 2}
              width="8"
              height={row + 4}
              rx="2"
            />
          </svg>
        </div>
      )}
      <Key
        items={[
          { name: t('lake.under', { v: STEPS[0] }), colour: colour(0) },
          ...STEPS.slice(0, -1).map((s, k) => ({ name: `${s}–${STEPS[k + 1]}`, colour: colour(k + 1) })),
          { name: `≥ ${STEPS.at(-1)} km²`, colour: colour(5) },
          { name: t('lake.tooHighShort', { top: lake.raw.top_cm }), colour: colour(6) },
        ]}
      />
      <Table
        head={[t('lake.yearHead'), t('lake.dryDays'), t('lake.fullDays'), t('lake.daysKnown')]}
        rows={table.map(([year, s]) => [year, num(s.dry, 0), num(s.full, 0), num(s.n, 0)])}
      />
    </div>
  );
}
