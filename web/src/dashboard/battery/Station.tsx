// A battery beside a transformer station, drawn: the light of the hour, cabinets by the size, and how full they are.
import { useId } from 'react';

import css from './battery.module.css';

type Rgb = readonly [number, number, number];
const mix = (a: Rgb, b: Rgb, f: number) => `rgb(${a.map((v, i) => Math.round(v + (b[i]! - v) * f)).join(' ')})`;
const clamp = (v: number) => Math.min(1, Math.max(0, v));

/** The height of the sun over Slovenia, -1 to 1, near enough for a picture; hours by the clock. */
export function sunAt(day: string, hour: number): number {
  const [year, month] = [Number(day.slice(0, 4)), Number(day.slice(5, 7))];
  const n = (Date.parse(day) - Date.UTC(year, 0, 1)) / 86_400_000;
  const tilt = -0.409 * Math.cos((2 * Math.PI * (n + 10)) / 365);
  const noon = month > 3 && month < 11 ? 13 : 12;
  return Math.sin(0.803) * Math.sin(tilt) + Math.cos(0.803) * Math.cos(tilt) * Math.cos(((hour - noon) * Math.PI) / 12);
}

const GROUND = 292;
const CELLS = 10;

export function Station({ time, day, level, kw, size, label }: { time: number; day: string; level: number; kw: number; size: number; label: string }) {
  const id = useId().replace(/[^\w-]/g, '');
  const sun = sunAt(day, time);
  const light = clamp((sun + 0.12) / 0.42);
  const dusk = clamp(1 - Math.abs(sun) / 0.22);
  const top = mix([10, 18, 38], [96, 160, 214], light);
  const low = `color-mix(in srgb, rgb(240 150 92) ${Math.round(dusk * 62)}%, ${mix([28, 42, 70], [206, 226, 240], light)})`;
  const winter = [12, 1, 2].includes(Number(day.slice(5, 7)));
  const land = (dark: Rgb, bright: Rgb) => mix(dark, bright, light);
  // 250 kWh in a cabinet; past eight they are drawn narrower, up to twenty
  const n = Math.min(20, Math.max(1, Math.round(size / 250)));
  const wide = Math.min(56, 452 / n - 5);
  const start = 700 - n * (wide + 5);
  const flow = Math.abs(kw) < 0.5 ? undefined : kw > 0 ? 'out' : 'in';
  const angle = (time - 13) / 9;
  return (
    <svg viewBox="0 0 720 360" className={css.station} role="img" aria-label={label}>
      <defs>
        <linearGradient id={`${id}s`} x2="0" y2="1"><stop stopColor={top} /><stop offset="1" stopColor={low} /></linearGradient>
        <linearGradient id={`${id}w`} x2="1" y2="0"><stop stopColor={land([60, 66, 76], [236, 232, 222])} /><stop offset="1" stopColor={land([40, 45, 54], [204, 199, 188])} /></linearGradient>
        <linearGradient id={`${id}c`} x2="0" y2="1"><stop stopColor={land([70, 80, 92], [250, 251, 252])} /><stop offset="1" stopColor={land([46, 54, 64], [208, 214, 220])} /></linearGradient>
        <radialGradient id={`${id}g`}><stop stopColor="#fff3c4" stopOpacity=".95" /><stop offset=".22" stopColor="#ffe08a" stopOpacity=".7" /><stop offset="1" stopColor="#ffd070" stopOpacity="0" /></radialGradient>
      </defs>
      <rect width="720" height="360" fill={`url(#${id}s)`} />
      {[[60, 40], [150, 88], [238, 30], [330, 70], [420, 26], [506, 84], [590, 44], [668, 96], [286, 112], [540, 18]].map(([x, y]) => <circle key={x} cx={x} cy={y} r="1.3" fill="#fff" opacity={clamp(1 - light * 2.4) * 0.8} />)}
      {sun > -0.1 && <circle cx={360 + angle * 380} cy={225 - Math.max(0, sun) ** 0.7 * 200} r="70" fill={`url(#${id}g)`} />}
      <path d="M0 216 70 178 128 200 214 142 268 172 332 120 398 174 452 156 520 188 596 146 660 182 720 160V360H0Z" fill={land([24, 34, 54], winter ? [186, 202, 216] : [128, 160, 178])} />
      <path d="M0 252C90 214 170 236 262 224S430 246 520 226 650 236 720 220V360H0Z" fill={land([16, 28, 34], winter ? [168, 178, 170] : [92, 132, 88])} />
      <path d="M0 282C140 268 300 276 460 270S640 276 720 268V360H0Z" fill={land([20, 32, 28], winter ? [214, 220, 218] : [122, 158, 92])} />
      {/* the line that comes down to the station */}
      <g stroke={land([10, 14, 20], [92, 78, 64])} fill="none">
        <path d="M36 292V96M20 108H52" strokeWidth="5" />
        <g strokeWidth="1.3"><path d="M0 92Q12 100 22 104M22 104Q80 150 112 184M50 104Q96 142 124 184M36 96Q88 142 118 184" /></g>
      </g>
      {/* the transformer station */}
      <path d="M78 194 90 178H196L210 194Z" fill={land([44, 34, 34], [150, 82, 62])} />
      <rect x="84" y="194" width="120" height="98" fill={`url(#${id}w)`} />
      <rect x="96" y="222" width="38" height="70" fill={land([34, 44, 50], [104, 126, 122])} />
      <rect x="150" y="222" width="38" height="70" fill={land([34, 44, 50], [104, 126, 122])} />
      {[232, 240, 248, 256].map((y) => <path key={y} d={`M100 ${y}H130M154 ${y}H184`} stroke={land([20, 28, 32], [70, 90, 88])} strokeWidth="2.4" />)}
      <path d="M142 201 151 216H133Z" fill="#f5c518" stroke="#222" strokeWidth="1.4" /><path d="M143 205 140 210H143.5L141 214" stroke="#222" strokeWidth="1.3" fill="none" />
      {light < 0.35 && <><circle cx="144" cy="199" r="24" fill={`url(#${id}g)`} opacity=".55" /><circle cx="144" cy="199" r="2.6" fill="#ffeeb8" /></>}
      {/* the slab, and the cable in a trench */}
      <rect x={start - 14} y={GROUND} width={728 - start} height="9" fill={land([52, 56, 60], [184, 184, 178])} />
      <path d={`M144 ${GROUND}V322H${start + 18}V${GROUND + 4}`} fill="none" stroke={land([12, 16, 20], [70, 62, 52])} strokeWidth="9" strokeLinejoin="round" />
      <path d={`M144 ${GROUND}V322H${start + 18}V${GROUND + 4}`} className={css.flow} data-flow={flow} />
      {Array.from({ length: n }, (_, i) => {
        const x = start + i * (wide + 5);
        return (
          <g key={i}>
            <rect x={x} y="190" width={wide} height="102" rx="2.5" fill={`url(#${id}c)`} stroke={land([24, 30, 38], [150, 158, 166])} />
            <path d={`M${x + 4} 197H${x + wide - 4}M${x + 4} 202H${x + wide - 4}M${x + 4} 207H${x + wide - 4}`} stroke={land([34, 42, 52], [168, 176, 184])} strokeWidth="1.6" />
            <rect x={x + wide * 0.2} y="214" width={wide * 0.6} height="70" rx="2" fill="#0d1a22" />
            {Array.from({ length: CELLS }, (_, c) => (
              <rect key={c} x={x + wide * 0.2 + 2} y={277.3 - c * 6.8} width={wide * 0.6 - 4} height="5.2" rx="1" fill="#3fd0a0" opacity={0.1 + 0.9 * clamp(level * CELLS - c)} />
            ))}
          </g>
        );
      })}
    </svg>
  ); // prettier-ignore
}
