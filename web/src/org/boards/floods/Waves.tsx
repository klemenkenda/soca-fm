// The flow at every gauge under each other on one axis of time, so that a wave is seen moving down the river: the last
// seven days as measured, the coming days as our forecast has them. Each gauge has a scale of its own, for a wave grows on its way.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../../../api/client';
import { dateFormat, formatSoon } from '../../../format';
import { placeName } from '../../../placeName';
import { BACK_DAYS, levelsOf, valueAt, type Gauge, type Reach } from './data';
import { flowOf } from './useNow';
import css from './floods.module.css';

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const [W, H] = [1000, 100];
/** Readings further apart than this are not joined. */
const GAP = 3 * HOUR;
/** A level is drawn where the curve comes near it; else it is only named, or it would flatten the curve. */
const NEAR = 1.6;
/** The height of a name in the plot, in hundredths of it: a line of 12 px in 92 px, see `.plot` and `.levelName`. */
const NAME = 21;

/** The names of the levels from the top down; levels too close for a name each share one, at the highest of them. */
export function namesOf<L extends { y: number }>(levels: L[]): L[][] {
  const groups: L[][] = [];
  for (const l of [...levels].sort((a, b) => a.y - b.y)) {
    const above = groups.at(-1);
    if (above && l.y - above[0]!.y < NAME) above.push(l);
    else groups.push([l]);
  }
  return groups;
}

/** Points as a path, with a new start after each gap. */
export function pathOf(points: { x: number; y: number | null; t: number }[]): string {
  let last: number | null = null;
  let d = '';
  for (const p of points) {
    if (p.y == null) continue;
    d += `${last === null || p.t - last > GAP ? 'M' : 'L'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
    last = p.t;
  }
  return d;
}

export function Waves({ reaches, flows, now }: { reaches: Reach[]; flows: Map<number, Schemas['SeriesChart']>; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const gauges = reaches.flatMap((r) => r.gauges).filter((g) => flows.has(g.entity_id));
  const [chosen, setChosen] = useState<number | null>(null);
  const start = now - BACK_DAYS * DAY;
  const end = Math.max(now + HOUR, ...gauges.map((g) => Date.parse(flows.get(g.entity_id)!.forecast?.values.at(-1)?.ts ?? '') || 0));
  const at = Math.min(Math.max(chosen ?? now, start), end);
  const share = (x: number) => ((x - start) / (end - start)) * 100;
  const days: number[] = [];
  // midnights in Slovenia: the first hour of a new day, looked for hour by hour
  const dayOf = (x: number) => new Date(x).toLocaleDateString('en-CA', { timeZone: 'Europe/Ljubljana' });
  for (let x = Math.ceil(start / HOUR) * HOUR; x < end; x += HOUR) if (dayOf(x) !== dayOf(x - HOUR)) days.push(x);
  const name = dateFormat(lang, { weekday: 'short', day: 'numeric', timeZone: 'Europe/Ljubljana' });
  if (gauges.length === 0) return null;
  return (
    <div className={css.waves}>
      <label className={css.when}>
        <span>
          {t(at > now ? 'floods.waves.expectedAt' : 'floods.waves.at')} <b>{formatSoon(new Date(at).toISOString(), lang)}</b>
        </span>
        <input type="range" min={start} max={end} step={HOUR / 2} value={at} aria-valuetext={formatSoon(new Date(at).toISOString(), lang)} onChange={(e) => setChosen(Number(e.target.value))} />
        <button type="button" disabled={chosen === null} onClick={() => setChosen(null)}>
          {t('floods.waves.now')}
        </button>
      </label>
      {gauges.map((g) => (
        <Row key={g.entity_id} gauge={g} chart={flows.get(g.entity_id)!} span={[start, end]} now={now} at={at} days={days.map(share)} line={share(at)} onPoint={(x) => setChosen(start + x * (end - start))} />
      ))}
      <div className={css.axis} aria-hidden="true">
        {days.map((d) => (
          <span key={d} style={{ left: `${share(d)}%` }}>
            {name.format(d)}
          </span>
        ))}
      </div>
    </div>
  ); // prettier-ignore
}

function Row({ gauge, chart, span: [start, end], now, at, days, line, onPoint }: {
  gauge: Gauge;
  chart: Schemas['SeriesChart'];
  span: [number, number];
  now: number;
  at: number;
  days: number[];
  line: number;
  onPoint: (share: number) => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { ts, value } = chart.data;
  const last = Date.parse(ts.at(-1) ?? '') || start;
  const coming = (chart.forecast?.values ?? []).filter((v) => Date.parse(v.ts) > last);
  const top = Math.max(0.1, ...value.map((v) => v ?? 0), ...coming.map((v) => v.p90 ?? v.p50 ?? 0));
  const levels = levelsOf(chart.rules);
  const drawn = levels.filter((l) => l.value <= top * NEAR);
  const high = Math.max(top, ...drawn.map((l) => l.value)) * 1.06;
  const x = (time: number) => ((time - start) / (end - start)) * W;
  const y = (v: number | null | undefined) => (v == null ? null : H - (v / high) * H);
  const measured = ts.map((s, i) => ({ t: Date.parse(s), x: x(Date.parse(s)), y: y(value[i]) })).filter((p) => p.t >= start);
  const middle = coming.map((v) => ({ t: Date.parse(v.ts), x: x(Date.parse(v.ts)), y: y(v.p50) }));
  const band = coming.filter((v) => v.p10 != null && v.p90 != null);
  const edge = (vs: typeof band, of: 'p10' | 'p90') => vs.map((v) => `${x(Date.parse(v.ts)).toFixed(1)} ${y(v[of])!.toFixed(1)}`);
  // now is what was measured last, as long as that is of now
  const newest = at <= now ? valueAt(ts, value, at) : null;
  const ahead = newest === null && at > last;
  const then = ahead ? valueAt(coming.map((v) => v.ts), coming.map((v) => v.p50 ?? null), at) : (newest ?? valueAt(ts, value, at)); // prettier-ignore
  const place = placeName(gauge.name, t);
  const all = new Intl.ListFormat(lang);
  // those of one name from the lowest level up: first, second and third
  const names = namesOf(drawn.map((l) => ({ ...l, y: y(l.value)! }))).map((of) => ({
    y: of[0]!.y,
    text: of.length === 1 ? of[0]!.label : t('floods.waves.levels', { which: all.format(of.map((l) => t(`floods.waves.level.${l.rule.slice(-1)}`)).reverse()) }),
  }));
  return (
    <figure className={css.row}>
      <figcaption>
        <b>{place}</b>
        <span className={css.reading}>{then == null ? '–' : `${ahead ? '≈ ' : ''}${flowOf(then, lang)}`}</span>
        <small>{t('floods.waves.scale', { flow: flowOf(high, lang) })}</small>
        {levels[0] && !drawn.includes(levels[0]) && <small>{t('floods.waves.first', { flow: flowOf(levels[0].value, lang) })}</small>}
      </figcaption>
      <div
        className={css.plot}
        onPointerMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          if (box.width > 0 && (e.pointerType === 'mouse' || e.buttons > 0)) onPoint((e.clientX - box.left) / box.width);
        }}
      >
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={t('floods.waves.of', { place })}>
          {days.map((d) => <path key={d} className={css.day} d={`M${d * 10} 0V${H}`} />)}
          {band.length > 1 && <path className={css.band} d={`M${edge(band, 'p90').join('L')}L${edge(band, 'p10').reverse().join('L')}Z`} />}
          {drawn.map((l) => <path key={l.rule} className={css.levelLine} data-level={l.level} d={`M0 ${y(l.value)}H${W}`} />)}
          <path className={css.measured} d={pathOf(measured)} />
          <path className={css.coming} d={pathOf(middle)} />
          <path className={css.nowLine} d={`M${x(now)} 0V${H}`} />
        </svg>
        {names.map((n) => <small key={n.y} className={css.levelName} style={{ top: `${n.y}%` }}>{n.text}</small>)}
        <i className={css.cursor} style={{ left: `${line}%` }} />
      </div>
    </figure>
  ); // prettier-ignore
}
