// The pictures that go with the snow: this winter against all others, the winters side by side, a date in all years.
import { memo, useMemo, useState } from 'react';

import board from '../dashboard.module.css';
import { Key, Plot, Table, line, monthName } from '../buoy/parts';
import css from '../lake/lake.module.css';
import { AllDays } from '../through/AllDays';
import { usualBySlot } from '../through/days';
import { BEGINS, choose, dateAt, meanOf, useFollowing, winterSlot, type Snow } from './data';
import own from './snow.module.css';
import { useWords, winterName } from './words';

const [LEFT, RIGHT, UP, DOWN] = [44, 10, 12, 28];
const TOP = 700;
const RULES = [0, 100, 200, 300, 400, 500, 600, 700];
const go = (snow: Snow, i: number) => choose(i === snow.today ? null : i);

const H = 380;
const y = (v: number) => UP + (1 - Math.min(TOP, v) / TOP) * (H - UP - DOWN);
const across = (slot: number, width: number) => LEFT + ((slot + 0.5) / 366) * (width - LEFT - RIGHT);

/** A line for every winter: the chosen one over all others, and the one with the most snow. */
const Lines = memo(function Lines({ snow, width, year, most }: { snow: Snow; width: number; year: number; most: number | undefined }) {
  const all = useMemo(
    () =>
      snow.winters.map((w) => ({
        year: w.year,
        d: line(
          Array.from({ length: w.to - w.from + 1 }, (_, k) => {
            const v = snow.value(w.from + k);
            return v === null ? null : [across(winterSlot(snow.date(w.from + k)), width), y(v)];
          }),
        ),
      })),
    [snow, width],
  );
  const kind = (w: number) => (w === year ? css.thisYear : w === most ? own.most : own.other);
  const order = (w: number) => (w === year ? 2 : w === most ? 1 : 0);
  return [...all].sort((a, b) => order(a.year) - order(b.year)).map((w) => <path key={w.year} d={w.d} className={kind(w.year)} />);
});

export function Winter({ snow }: { snow: Snow }) {
  const { t, lang, num, say } = useWords(snow);
  const index = useFollowing(snow);
  const year = snow.winterOf(index);
  const usual = useMemo(() => usualBySlot(snow, winterSlot), [snow]);
  const most = useMemo(() => [...snow.ranked].sort((a, b) => b.deepest - a.deepest)[0], [snow]);
  const winter = snow.winters.find((w) => w.year === year)!;
  const dayOf = (slot: number) => {
    const d = dateAt(slot);
    const i = snow.indexOf(Date.UTC(year + (d.getUTCMonth() < BEGINS ? 1 : 0), d.getUTCMonth(), d.getUTCDate()));
    return i < 0 || i > snow.today ? null : i;
  };
  const date = (slot: number) => new Intl.DateTimeFormat(lang === 'sl' ? 'sl-SI' : 'en-GB', { day: 'numeric', month: 'long', timeZone: 'UTC' }).format(dateAt(slot));
  return (
    <>
      <Plot
        height={H}
        n={366}
        left={LEFT}
        right={RIGHT}
        label={t('snow.winterLabel', { winter: winterName(year) })}
        read={(slot) => {
          if (slot === null)
            return (
              <p className={css.read}>
                {t(winter.to === snow.today && !winter.whole ? 'snow.winterSoFar' : 'snow.winterSays', { winter: winterName(year), v: num(winter.deepest), day: new Intl.DateTimeFormat(lang === 'sl' ? 'sl-SI' : 'en-GB', { dateStyle: 'long', timeZone: 'UTC' }).format(snow.date(winter.on)) })}
              </p>
            );
          const [i, u] = [dayOf(slot), usual[slot]];
          return (
            <p className={css.read}>
              {i !== null ? `${say(i)}. ` : `${date(slot)}. `}
              {u && t('snow.usually', { low: num(u.low), middle: num(u.middle), high: num(u.high) })}
            </p>
          );
        }}
      >
        {(width, at) => {
          const x = (slot: number) => across(slot, width);
          const edge = (of: 'low' | 'high') => usual.flatMap((u, s) => (u ? [`${x(s).toFixed(1)} ${y(u[of]).toFixed(1)}`] : []));
          const marked = at ?? winterSlot(snow.date(index));
          const i = dayOf(marked);
          const value = i === null ? null : snow.value(i);
          return (
            <>
              {RULES.map((v) => (
                <g key={v}>
                  <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
                  <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                    {v}
                  </text>
                </g>
              ))}
              {Array.from({ length: 12 }, (_, m) => (m % (width < 460 ? 2 : 1) === 0 ? (
                <text key={m} x={x(winterSlot(new Date(Date.UTC(2024, m, 15))))} y={H - 8} textAnchor="middle">
                  {monthName(m, lang)}
                </text>
              ) : null))}
              <path d={`M${[...edge('high'), ...edge('low').reverse()].join('L')}Z`} className={css.usual} />
              <path d={line(usual.map((u, s) => (u ? [x(s), y(u.middle)] : null)))} className={css.median} />
              <Lines snow={snow} width={width} year={year} most={most?.year} />
              <path d={`M${x(marked)} ${UP}V${H - DOWN}`} className={css.cursor} />
              {value !== null && <circle cx={x(marked)} cy={y(value)} r="5" className={css.dot} />}
            </>
          );
        }}
      </Plot>
      <Key
        items={[
          { name: t('snow.winterName', { winter: winterName(year) }), colour: 'var(--field-weather)', kind: 'line' },
          ...(most && most.year !== year ? [{ name: t('snow.mostName', { winter: winterName(most.year) }), colour: 'var(--field-mobility)', kind: 'line' as const }] : []),
          { name: t('lake.median'), colour: 'var(--muted)', kind: 'line' },
          { name: t('snow.eightOfTen'), colour: 'color-mix(in srgb, var(--field-water) 24%, var(--panel))' },
          { name: t('snow.others'), colour: 'color-mix(in srgb, var(--field-water) 40%, var(--panel))', kind: 'line' },
        ]}
      />
      <Table
        head={[t('lake.month'), t('snow.usualDepth'), t('snow.eightOfTen')]}
        rows={Array.from({ length: 12 }, (_, k) => (k + BEGINS) % 12).map((m) => {
          const slot = winterSlot(new Date(Date.UTC(2024, m, 15)));
          const u = usual[slot];
          return [date(slot), u ? `${num(u.middle)} cm` : '', u ? `${num(u.low)}–${num(u.high)} cm` : ''];
        })}
      />
    </>
  );
}

interface Column {
  name: string;
  value: number;
  /** The day it stands for. */
  at: number;
  part?: boolean;
  here?: boolean;
  /** Whether its name stands below; by default every few of them. */
  named?: boolean;
}
/** A bar for every year: a click goes to its day. */
function Columns({ snow, columns, label, idle, read, unit }: { snow: Snow; columns: Column[]; label: string; idle: string; read: (c: Column) => string; unit: string }) {
  const high = 274;
  const UP = 26;
  const top = 100 * Math.ceil(Math.max(100, ...columns.map((c) => c.value)) / 100);
  const y = (v: number) => UP + (1 - v / top) * (high - UP - DOWN);
  return (
    <Plot height={high} n={columns.length} left={LEFT} right={RIGHT} label={label} read={(k) => <p className={css.read}>{k === null ? idle : read(columns[k]!)}</p>}>
      {(width, at) => {
        const step = (width - LEFT - RIGHT) / columns.length;
        const every = Math.ceil(56 / step);
        return (
          <>
            {RULES.filter((v) => v <= top && (top <= 400 || v % 200 === 0)).map((v) => (
              <g key={v}>
                <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
                <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                  {v}
                </text>
              </g>
            ))}
            {columns.map((c, k) => (
              <g key={c.at} onClick={() => go(snow, c.at)}>
                <rect x={LEFT + k * step} y={UP} width={step} height={high - UP - DOWN} fill={at === k ? 'var(--accent-wash)' : 'transparent'} style={{ cursor: 'pointer' }} />
                <rect
                  className={own.bar}
                  data-here={c.here || undefined}
                  data-part={c.part || undefined}
                  x={LEFT + k * step + Math.min(1, step * 0.15)}
                  y={c.value > 0 ? Math.min(y(c.value), y(0) - 1) : y(0)}
                  width={Math.max(1, step - Math.min(2, step * 0.3))}
                  height={c.value > 0 ? Math.max(1, y(0) - y(c.value)) : 0}
                  rx={Math.min(2, step / 4)}
                />
                {(c.named ?? k % every === 0) && k * step < width - LEFT - RIGHT - 20 && (
                  <text x={LEFT + (k + 0.5) * step} y={high - 8} textAnchor="middle">
                    {c.name}
                  </text>
                )}
              </g>
            ))}
            <text x={LEFT} y={12} textAnchor="start">
              {unit}
            </text>
          </>
        );
      }}
    </Plot>
  );
}

/** Two times of thirty winters, as climate is described. */
const TIMES = [[1961, 1990], [1991, 2020]] as const;

export function Ranking({ snow }: { snow: Snow }) {
  const { t, day, num } = useWords(snow);
  const index = useFollowing(snow);
  const [deepestFirst, setDeepestFirst] = useState(false);
  const year = snow.winterOf(index);
  const rank = useMemo(() => new Map(snow.ranked.map((w) => [w.year, 1 + snow.ranked.filter((o) => o.deepest > w.deepest).length])), [snow]);
  const winters = deepestFirst ? [...snow.winters].sort((a, b) => b.deepest - a.deepest || b.year - a.year) : snow.winters;
  const [then, lately] = TIMES.map(([from, to]) => ({
    deepest: meanOf(snow, from, to, (w) => w.deepest),
    cover: meanOf(snow, from, to, (w) => w.cover.days),
  }));
  const state = (y: number, whole: boolean) => (whole ? t('snow.place', { n: rank.get(y), of: snow.ranked.length }) : t(y === snow.winters.at(-1)!.year ? 'snow.notOver' : 'snow.notWhole'));
  const now = snow.winters.find((w) => w.year === year)!;
  return (
    <>
      <div className={own.sort}>
        <div className={board.segment} role="group" aria-label={t('snow.order')}>
          {[false, true].map((v) => (
            <button key={String(v)} type="button" aria-pressed={deepestFirst === v} onClick={() => setDeepestFirst(v)}>
              {t(v ? 'snow.byDepth' : 'snow.byYear')}
            </button>
          ))}
        </div>
      </div>
      <Columns
        snow={snow}
        columns={winters.map((w) => ({ name: winterName(w.year), value: w.deepest, at: w.on, part: !w.whole, here: w.year === year, named: deepestFirst ? undefined : w.year % 10 === 0 }))}
        label={t('snow.wintersLabel')}
        unit={t('snow.deepestCm')}
        idle={`${t('snow.winterName', { winter: winterName(year) })}: ${num(now.deepest)} cm, ${day(now.on)}; ${state(year, now.whole)}.`}
        read={(c) => {
          const w = snow.winters.find((o) => o.on === c.at)!;
          return `${t('snow.winterName', { winter: c.name })}: ${num(c.value)} cm, ${day(c.at)}; ${state(w.year, w.whole)}.`;
        }}
      />
      {then?.deepest != null && lately?.deepest != null && (
        <div className={css.notes}>
          <p>{t('snow.times', { a: num(then.deepest), b: num(lately.deepest) })} {t('snow.timesCover', { a: num(then.cover!), b: num(lately.cover!) })}</p>
          <p>{t('snow.timesCare')}</p>
        </div>
      )}
      <Table
        head={[t('snow.winter'), t('snow.deepestCm'), t('snow.on'), t('snow.coverFrom'), t('snow.coverTo'), t('snow.coverDays'), t('snow.freshSum')]}
        rows={[...winters].reverse().map((w) => [`${winterName(w.year)}${w.whole ? '' : ' *'}`, num(w.deepest), day(w.on, 'medium'), day(w.cover.from, 'medium'), day(w.cover.to, 'medium'), num(w.cover.days), num(w.fresh)])}
      />
    </>
  );
}

export function SameDay({ snow }: { snow: Snow }) {
  const { t, lang, day, depth } = useWords(snow);
  const index = useFollowing(snow);
  const d = snow.date(index);
  const date = new Intl.DateTimeFormat(lang === 'sl' ? 'sl-SI' : 'en-GB', { day: 'numeric', month: 'long', timeZone: 'UTC' }).format(d);
  const columns: Column[] = [];
  for (let y = snow.date(0).getUTCFullYear(); y <= snow.date(snow.today).getUTCFullYear(); y++) {
    const i = snow.indexOf(Date.UTC(y, d.getUTCMonth(), d.getUTCDate()));
    const value = i > snow.today ? null : snow.value(i);
    if (value !== null) columns.push({ name: String(y), value, at: i, here: i === index, named: y % 10 === 0 });
  }
  return (
    <Columns
      snow={snow}
      columns={columns}
      label={t('snow.sameLabel', { date })}
      unit="cm"
      idle={t('snow.sameSays', { date })}
      read={(c) => `${day(c.at)}: ${depth(c.value)}`}
    />
  );
}

const STEPS = [1, 50, 100, 200, 300, 450];
const COLOURS = ['--lake-dry', '--seq-1', '--seq-2', '--seq-3', '--seq-4', '--seq-5', '--lake-over'];

export function All({ snow }: { snow: Snow }) {
  const { t, say } = useWords(snow);
  return (
    <AllDays
      days={snow}
      index={useFollowing(snow)}
      choose={(i) => go(snow, i)}
      colours={COLOURS}
      step={(v) => STEPS.filter((s) => v >= s).length}
      begins={BEGINS}
      says={t('snow.allSays')}
      say={say}
      label={(from, to) => t('snow.allLabel', { from, to: to + 1 })}
      names={[t('snow.bareShort'), ...STEPS.slice(0, -1).map((s, k) => `${s}–${STEPS[k + 1]! - 1}`), `≥ ${STEPS.at(-1)} cm`]}
    />
  );
}
