// One rain front over the whole country: every station against its own usual level, on the map and in rows from west to east.
import { useMemo } from 'react';

import { useMapBase } from '../../api/queries';
import { Attribution } from '../../components/Attribution';
import { SloveniaMap } from '../../components/overview/SloveniaMap';
import { Key, useWidth } from '../buoy/parts';
import { at, useNetwork, usePlayer, type Network } from './data';
import { Known } from './Known';
import css from './radiation.module.css';
import { hourMarks, useWords } from './words';

export function Front() {
  return <Known query={useNetwork()}>{(d) => (d.stations.length > 0 ? <Crossing d={d} /> : null)}</Known>;
}

/** Percent above the usual level at which each colour but the first begins. */
const EDGES = [15, 30, 60, 100];
/** Grey where nothing much happens, then one colour, stronger with the rise. */
const COLOURS = ['color-mix(in oklab, var(--field-other) 38%, var(--panel))', ...[34, 56, 78, 100].map((v) => `color-mix(in oklab, var(--field-radiation) ${v}%, var(--panel))`)];
const colourOf = (percent: number) => COLOURS[EDGES.filter((e) => percent >= e).length]!;
const ROW = 5;

function Crossing({ d }: { d: Network }) {
  const { t, num, clock, date } = useWords();
  const base = useMapBase();
  const start = Date.parse(d.start!);
  const steps = Math.max(...d.stations.map((s) => s.values.length)) - 1;
  const end = steps / 2;
  const player = usePlayer(end, 1.3, 0);
  // from west to east
  const rows = useMemo(() => [...d.stations].sort((a, b) => a.lon - b.lon).map((s) => ({ s, percent: s.values.map((v) => (v == null ? null : (v / s.usual.middle - 1) * 100)) })), [d]);
  // the map changes with the half hours, not with every frame
  const step = Math.round(player.time * 2);
  const now = start + step * 1_800_000;
  const stations = useMemo(
    () =>
      rows.flatMap(({ s, percent }) => {
        const p = at(percent, step);
        const v = at(s.values, step);
        if (p === null || v === null) return [];
        return [{ key: s.entity_id, lon: s.lon, lat: s.lat, colour: colourOf(p), r: 9 + 9 * Math.min(1, Math.max(0, p) / 150), href: `/entities/${s.entity_id}`, tip: t('radiation.front.tip', { name: s.name, v: num(v), usual: num(s.usual.middle) }) }];
      }),
    [rows, step, t, num],
  );
  const raised = rows.filter(({ percent }) => (at(percent, step) ?? 0) >= EDGES[1]!).length;
  const marks = useMemo(() => hourMarks(start, end, 3, clock), [start, end, clock]);
  const names = [...EDGES.map((e, i) => (i ? t('radiation.front.from', { a: EDGES[i - 1], b: e }) : t('radiation.front.below', { v: e }))), t('radiation.front.above', { v: EDGES.at(-1) })];
  return (
    <>
      <p className={css.lead}>{t('radiation.front.lead')}</p>
      <div className={css.front}>
        <div>
          <SloveniaMap base={base.data} stations={stations} label={t('radiation.front.map', { time: clock(now) })} />
          <Key items={names.map((name, i) => ({ name, colour: COLOURS[i]! }))} />
        </div>
        <div>
          <p className={css.tag}>{date(now)}</p>
          <p className={css.clock}>{clock(now)}</p>
          <p className={css.count}>{t('radiation.front.count', { n: raised, of: rows.length, v: EDGES[1] })}</p>
          <div className={css.controls}>
            <button type="button" className={css.play} onClick={player.toggle}>
              {t(player.playing ? 'lake.pause' : 'lake.play')}
            </button>
          </div>
          <label className={css.slider}>
            <span>{t('radiation.front.time')}</span>
            <output>{clock(now)}</output>
            <input type="range" aria-label={t('radiation.front.time')} min={0} max={end} step={0.5} value={step / 2} onChange={(e) => player.choose(Number(e.target.value))} aria-valuetext={t('radiation.front.say', { time: clock(now), n: raised })} />
          </label>
        </div>
      </div>
      <Rows rows={rows} end={end} time={player.time} marks={marks} title={t('radiation.front.rows')} west={t('radiation.front.west')} east={t('radiation.front.east')} />
      <div className={css.notes}>
        <p>
          <strong>{t('radiation.measured')}</strong> {t('radiation.front.how')}
        </p>
      </div>
      <Attribution credits={d.attribution} />
    </>
  );
}

function Rows({ rows, end, time, marks, title, west, east }: {
  rows: { s: Network['stations'][number]; percent: (number | null)[] }[];
  end: number;
  time: number;
  marks: { at: number; text: string }[];
  title: string;
  west: string;
  east: string;
}) {
  const { ref, width } = useWidth();
  const [left, top] = [52, 24];
  const inner = Math.max(1, width - left - 10);
  const high = rows.length * ROW;
  const x = (h: number) => left + (h / (end + 0.5)) * inner;
  const cells = useMemo(
    () =>
      rows.map(({ s, percent }, r) =>
        percent.map((p, i) => p !== null && <rect key={`${s.entity_id} ${i}`} x={left + (i / (end + 0.5) / 2) * inner} y={top + r * ROW} width={inner / (end + 0.5) / 2 + 0.3} height={ROW - 0.6} fill={colourOf(p)} />),
      ),
    [rows, end, inner, left, top],
  );
  return (
    <div ref={ref} className={css.course}>
      {width > 0 && (
        <svg width={width} height={top + high + 24} viewBox={`0 0 ${width} ${top + high + 24}`} role="img" aria-label={title} style={{ cursor: 'default' }}>
          <text x={left} y={13} className={css.panel}>
            {title}
          </text>
          <text x={left - 6} y={top + 10} textAnchor="end">
            {west}
          </text>
          <text x={left - 6} y={top + high - 2} textAnchor="end">
            {east}
          </text>
          {cells}
          {marks.map((m) => (
            <text key={m.at} x={x(m.at)} y={top + high + 17} textAnchor={x(m.at) > width - 24 ? 'end' : 'middle'}>
              {m.text}
            </text>
          ))}
          <g className={css.now} transform={`translate(${x(time + 0.25).toFixed(1)} 0)`}>
            <path d={`M0 ${top - 3}V${top + high + 3}`} />
          </g>
        </svg>
      )}
    </div>
  );
}
