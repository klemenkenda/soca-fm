// The valley at one moment: the height of the sun and the night by the clock, the light on the panels by the output of
// the sun, the water by that of the rivers, and the current on the line by what comes over the borders.
import { memo } from 'react';

import { GATES, HOUSES, RIVER, ROWS, SIZE, windowsOf, WIRES } from './valley';
import css from './sun.module.css';
import valley from './valley.webp';

export interface Moment {
  ms: number;
  /** The sine of the sun's height. */
  height: number;
  /** From 0 where it rises to 1 where it sets. */
  way: number;
  clouds: number;
  solar: number;
  hydro: number;
  /** Above 0 into Slovenia. */
  imports: number;
}
const clamp = (v: number, low = 0, high = 1) => Math.min(high, Math.max(low, v));
const blend = (a: number[], b: number[], t: number) => `rgb(${a.map((v, i) => Math.round(v + (b[i]! - v) * t)).join(' ')})`;
const LIT = HOUSES.flatMap(windowsOf).filter((_, i) => i % 4 !== 2);
/** MW of all the rivers together at which every opening of the dam runs. */
const FULL = 1000;

export const Place = memo(function Place({ m, label }: { m: Moment; label: string }) {
  const day = clamp((m.height + 0.12) / 0.32);
  const low = clamp(1 - Math.abs(m.height) / 0.24) * (1 - m.clouds * 0.7); // the red of morning and evening
  const grey = Math.min(1, m.clouds * 1.2);
  const top = blend([8, 18, 44], [64 + 88 * grey, 138 + 24 * grey, 208 - 34 * grey], day);
  const foot = blend([26, 42, 78], [184 + 16 * grey, 216 - 10 * grey, 240 - 26 * grey], day);
  const light = 0.3 + 0.7 * day * (1 - 0.24 * m.clouds);
  // over the sky from the left to the right, higher the higher it stands
  const [sunX, sunY] = [780 + 660 * m.way, 345 - 285 * m.height];
  const water = clamp(m.hydro / FULL, 0, 1);
  const flow = clamp(Math.abs(m.imports) / 900, 0.12, 1);
  return (
    <div className={css.place} role="img" aria-label={label} style={{ background: `linear-gradient(${top}, ${foot} 52%)` }}>
      <svg viewBox={`0 0 ${SIZE.width} ${SIZE.height}`} preserveAspectRatio="xMidYMax slice" aria-hidden="true">
        <defs>
          <radialGradient id="sun-glow">
            <stop offset="0.16" stopColor="#fffbe4" />
            <stop offset="0.24" stopColor="#ffeeb0" stopOpacity="0.6" />
            <stop offset="1" stopColor="#ffe9a8" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="sun-dusk" x2="0" y2="1">
            <stop offset="0" stopColor="#ff9a56" stopOpacity="0" />
            <stop offset="1" stopColor="#ff9a56" stopOpacity="0.85" />
          </linearGradient>
          <linearGradient id="sun-panel" x2="1" y2="0">
            <stop offset="0" stopColor="#ffe08a" stopOpacity="0.25" />
            <stop offset="0.55" stopColor="#fff6d8" />
            <stop offset="1" stopColor="#ffe08a" stopOpacity="0.35" />
          </linearGradient>
          <filter id="sun-soft" x="-20%" y="-60%" width="140%" height="220%">
            <feGaussianBlur stdDeviation="17" />
          </filter>
        </defs>
        <rect width={SIZE.width} height="400" fill="url(#sun-dusk)" opacity={low} />
        {day < 0.6 && STARS.map(([x, y, r]) => <circle key={x} cx={x} cy={y} r={r} fill="#fff" opacity={clamp(0.85 - day * 1.6) * (1 - m.clouds)} />)}
        {m.height > -0.06 && <circle cx={sunX} cy={sunY} r="150" fill="url(#sun-glow)" opacity={1 - m.clouds * 0.93} />}
        <g filter="url(#sun-soft)" opacity={clamp(m.clouds * 1.25)} fill={blend([52, 60, 76], [176, 184, 194], day)}>
          {CLOUDS.map(([x, y, w, h]) => (
            <ellipse key={x} cx={x} cy={y} rx={w} ry={h} />
          ))}
        </g>
        <image href={valley} width={SIZE.width} height={SIZE.height} style={{ filter: `brightness(${light.toFixed(3)}) saturate(${(0.55 + 0.45 * day * (1 - 0.35 * m.clouds)).toFixed(3)})` }} />
        <g fill="url(#sun-panel)" opacity={clamp(m.solar / 1000) * 0.72}>
          {ROWS.map((d) => (
            <path key={d} d={d} />
          ))}
        </g>
        <g opacity={0.35 + 0.65 * day}>
          {GATES.map((g, i) => {
            const open = clamp(water * GATES.length - i);
            return open > 0 && <path key={g.x} className={css.fall} opacity={0.35 + 0.6 * open} strokeWidth={g.width * (0.45 + 0.55 * open)} d={`M${g.x + g.width / 2} ${g.top + 6}V${g.foot + 5}`} />;
          })}
          <g className={css.foam} opacity={0.18 + 0.75 * water}>
            {FOAM.map((d) => (
              <path key={d} d={d} clipPath="url(#sun-river)" />
            ))}
          </g>
          <clipPath id="sun-river">
            <path d={RIVER} />
          </clipPath>
        </g>
        <g fill="#ffd98a" opacity={clamp(1 - day * 1.7)}>
          {LIT.map(([x, y, n]) => (
            <rect key={`${x} ${y}`} x={x - n * 0.2} y={y - n * 0.2} width={n * 1.5} height={n * 1.7} />
          ))}
        </g>
        {WIRES.map((d) => (
          <path key={d} d={d} className={css.wire} style={{ stroke: blend([120, 134, 150], [58, 66, 74], day) }} />
        ))}
        {Math.abs(m.imports) >= 5 && (
          <g className={css.current} data-way={m.imports > 0 ? 'in' : 'out'} style={{ opacity: 0.45 + 0.55 * flow, strokeWidth: 2.5 + 3.5 * flow }}>
            {WIRES.slice(0, 2 + Math.round(4 * flow)).map((d) => (
              <path key={d} d={d} pathLength="600" />
            ))}
          </g>
        )}
      </svg>
    </div>
  );
});

const STARS = Array.from({ length: 46 }, (_, i) => [(i * 379.7) % 1600, 14 + ((i * 131.3) % 215), 0.8 + ((i * 7) % 5) * 0.28] as const);
const CLOUDS = [[90, 170, 230, 50], [380, 95, 260, 62], [560, 215, 220, 40], [820, 120, 290, 70], [1010, 220, 240, 42], [1180, 85, 270, 66], [1420, 185, 260, 56], [1590, 80, 200, 60], [640, 30, 300, 46], [1300, 20, 320, 44]] as const; // prettier-ignore
/** Streaks of foam on the river, from the dam to the front. */
const FOAM = Array.from({ length: 26 }, (_, i) => {
  const a = (i + 0.5) / 26;
  const [x0, x1] = [1068 + 240 * a, 1000 + 640 * a];
  return `M${x0.toFixed(0)} 512Q${(x0 + (x1 - x0) * 0.28).toFixed(0)} ${620 + ((i * 37) % 30)} ${x1.toFixed(0)} 772`;
});
