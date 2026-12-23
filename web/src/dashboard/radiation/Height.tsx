// The usual level of the stations against their height. There is no line through them, because the data show none.
import { useMemo, useState, type PointerEvent } from 'react';

import { Attribution } from '../../components/Attribution';
import { Table, ticks, useWidth } from '../buoy/parts';
import { useNetwork, type Network } from './data';
import { Known } from './Known';
import css from './radiation.module.css';
import { useWords } from './words';

export function Height() {
  return <Known query={useNetwork()}>{(d) => (d.stations.some((s) => s.elevation_m != null) ? <Heights d={d} /> : null)}</Known>;
}

const [LEFT, RIGHT, TOP, HIGH] = [40, 14, 26, 300];

function Heights({ d }: { d: Network }) {
  const { t, num } = useWords();
  const { ref, width } = useWidth();
  const all = useMemo(() => d.stations.flatMap((s) => (s.elevation_m == null ? [] : [{ id: s.entity_id, name: s.name, m: s.elevation_m, usual: s.usual }])).sort((a, b) => a.m - b.m), [d]);
  const highest = all.at(-1)!;
  const most = all.reduce((a, b) => (b.usual.middle > a.usual.middle ? b : a));
  const [chosen, choose] = useState(highest.id);
  const s = all.find((k) => k.id === chosen) ?? highest;
  const more = all.filter((k) => k.usual.middle > s.usual.middle).length;
  const top = Math.max(...all.map((k) => k.usual.high)) * 1.05;
  const x = (m: number) => LEFT + (m / (highest.m * 1.03)) * (width - LEFT - RIGHT);
  const y = (v: number) => TOP + (1 - v / top) * (HIGH - TOP);
  const point = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const [px, py] = [e.clientX - box.left, e.clientY - box.top];
    const near = all.map((k) => ({ k, far: Math.hypot(x(k.m) - px, y(k.usual.middle) - py) })).reduce((a, b) => (b.far < a.far ? b : a));
    if (near.far < 40) choose(near.k.id);
  };
  return (
    <>
      <p className={css.lead}>{t('radiation.height.lead')}</p>
      <p className={css.result} aria-live="polite">
        {t('radiation.height.says', { name: s.name, m: num(s.m), v: num(s.usual.middle), low: num(s.usual.low), high: num(s.usual.high), n: more })}
      </p>
      <div ref={ref} className={css.course}>
        {width > 0 && (
          <svg
            width={width}
            height={HIGH + 44}
            viewBox={`0 0 ${width} ${HIGH + 44}`}
            role="slider"
            tabIndex={0}
            aria-label={t('radiation.height.slider')}
            aria-valuemin={0}
            aria-valuemax={all.length - 1}
            aria-valuenow={all.indexOf(s)}
            aria-valuetext={t('radiation.height.say', { name: s.name, m: num(s.m), v: num(s.usual.middle) })}
            style={{ cursor: 'default' }}
            onPointerMove={point}
            onPointerDown={point}
            onKeyDown={(e) => {
              const i = all.indexOf(s);
              const to = { ArrowLeft: i - 1, ArrowDown: i - 1, ArrowRight: i + 1, ArrowUp: i + 1, Home: 0, End: all.length - 1 }[e.key];
              if (to === undefined) return;
              e.preventDefault();
              choose(all[Math.min(all.length - 1, Math.max(0, to))]!.id);
            }}
          >
            <text x={LEFT} y={12} className={css.panel}>
              {t('radiation.height.y')}
            </text>
            {ticks(0, top, 5).map((v) => (
              <g key={v}>
                <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} data-zero={v === 0 ? '' : undefined} />
                <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                  {v}
                </text>
              </g>
            ))}
            {[0, 500, 1000, 1500, 2000, 2500].map((m) => (
              <text key={m} x={x(m)} y={HIGH + 18} textAnchor="middle">
                {num(m)}
              </text>
            ))}
            <text x={width - RIGHT} y={HIGH + 36} textAnchor="end">
              {t('radiation.height.x')}
            </text>
            <path className={css.spread} d={`M${x(s.m)} ${y(s.usual.low)}V${y(s.usual.high)}`} />
            {all.map((k) => (
              <circle key={k.id} className={css.place} cx={x(k.m)} cy={y(k.usual.middle)} r={k === s ? 7 : 5} data-on={k === s || undefined} />
            ))}
            {[...new Set([highest, most, s])].map((k) => (
              <text key={k.id} className={css.halo} x={x(k.m) + (x(k.m) > width * 0.7 ? -11 : 11)} y={y(k.usual.middle) + 4} textAnchor={x(k.m) > width * 0.7 ? 'end' : 'start'}>
                {k.name}
              </text>
            ))}
          </svg>
        )}
      </div>
      <div className={css.notes}>
        <p>
          <strong>{t('radiation.measured')}</strong> {t('radiation.height.how', { n: all.length, of: d.stations.length })}
        </p>
      </div>
      <Table head={[t('radiation.height.station'), t('radiation.height.x'), t('radiation.level')]} rows={all.map((k) => [k.name, num(k.m), num(k.usual.middle)])} />
      <Attribution credits={d.attribution} />
    </>
  );
}
