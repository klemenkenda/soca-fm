// The landscape with the instrument. What is measured moves it: rain, snow, the hour, the level. The dots and the rays are
// drawn to explain, and the page says so. All that moves is painted in one loop outside of React.
import { useEffect, useRef } from 'react';

import { clamp, CM, HORIZON, INSTRUMENT, type Air } from './air';
import { Backdrop } from './Backdrop';
import css from './radiation.module.css';

interface Dot {
  x: number;
  y: number;
  /** Not there; carried down by a drop; on the ground. */
  state: 'none' | 'fall' | 'ground';
  turn: number;
  seen: number;
}
const random = (i: number, k: number) => Math.abs(Math.sin(i * 12.9898 + k * 78.233) * 43758.5453) % 1;
/** So many float in the air at any time, and so many at most lie on the ground. */
const FLOATING = 42;
const WASHED = 170;
const FULL = 190; // nSv/h of rise at which all of them lie there
const drops = Array.from({ length: 420 }, (_, i) => ({ x: random(i, 1), y: random(i, 2), near: random(i, 3) ** 1.6, when: random(i, 4) }));
const flakes = drops.slice(0, 260);
const rays = Array.from({ length: 34 }, (_, i) => ({ x: random(i, 5), y: random(i, 6), lean: random(i, 7) - 0.5, late: random(i, 8) * 7, every: 3 + random(i, 9) * 4, luck: random(i, 10), stops: random(i, 15) }));

/** `falling`: whether what falls is snow. */
export function Place({ air, still, width, height, falling = 'rain' }: { air: Air; still: boolean; width: number; height: number; falling?: 'rain' | 'snow' }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const aim = useRef(air);
  const wake = useRef(() => {});
  const calm = useRef(still);
  useEffect(() => {
    aim.current = air;
    calm.current = still;
    wake.current();
  }, [air, still]);

  useEffect(() => {
    const el = canvas.current;
    const ctx = el?.getContext('2d');
    if (!el || !ctx) return;
    const dense = Math.min(2, window.devicePixelRatio || 1);
    [el.width, el.height] = [Math.round(width * dense), Math.round(height * dense)];
    ctx.scale(dense, dense);
    const field = HORIZON * height;
    const foot = INSTRUMENT.y * height;
    const surface = () => foot - shown.snow * CM * height;
    let shown = { rain: aim.current.rain, gather: aim.current.gather, snow: aim.current.snow };
    const floating = Array.from({ length: FLOATING }, (_, i) => ({ x: random(i, 11), up: random(i, 12), turn: random(i, 13) * 6.28 }));
    const washed: Dot[] = Array.from({ length: WASHED }, (_, i) => ({ x: random(i, 21), y: 0, state: 'none', turn: random(i, 23) * 6.28, seen: 0 }));
    // where a washed one lies: on the ground, or on the snow that covers it
    const spot = (i: number) => {
      const near = shown.snow > 1 ? surface() + 0.04 * height : 0.98 * height;
      return field + (0.14 + 0.86 * random(i, 14)) * (near - field);
    };
    let [frame, last, seen, tick] = [0, 0, true, 0];

    const paint = (time: number, gone: number, jump: boolean) => {
      const a = aim.current;
      const s = time / 1000;
      const ease = jump ? 1 : 1 - Math.exp(-gone / 350);
      shown = { rain: shown.rain + (a.rain - shown.rain) * ease, gather: shown.gather + (a.gather - shown.gather) * ease, snow: shown.snow + (a.snow - shown.snow) * ease };
      const wet = clamp(shown.rain / 14) ** 0.6;
      const size = Math.max(2.4, height / 165);
      const want = Math.round(clamp(a.lying / FULL) ** 0.85 * WASHED);
      let down = washed.filter((d) => d.state !== 'none').length;
      tick++;
      washed.forEach((d, i) => {
        if (d.state === 'none' && down < want && (jump || random(i, tick) < 0.06)) {
          [d.state, d.y, d.seen] = jump ? ['ground', spot(i), 1] : ['fall', -20 - random(i, tick + 1) * 0.5 * height, 1];
          down++;
        } else if (d.state === 'ground' && down > want && (jump || random(i, tick) < 0.04)) {
          d.state = 'none'; // it has decayed
          down--;
        }
        if (d.state === 'fall') {
          d.y += (gone / 1000) * height * 1.3;
          if (d.y >= spot(i)) d.state = 'ground';
        }
        if (d.state === 'ground') d.y = spot(i);
        if (d.state === 'none') d.seen = jump ? 0 : Math.max(0, d.seen - gone / 700);
      });

      ctx.clearRect(0, 0, width, height);
      ctx.lineCap = 'round';
      // what comes out of the ground all the time: the deeper the snow, the more of it ends there
      const deep = foot - surface();
      for (const r of rays) {
        const t = ((s + r.late) % r.every) / 1.3;
        const on = calm.current ? 0.7 : t < 1 ? Math.sin(t * Math.PI) : 0;
        if (on <= 0) continue;
        const through = deep < 2 || r.luck < a.ground - 0.12;
        const [x, y] = [r.x * width, foot + 0.08 * height * r.y];
        const long = through ? deep + (0.1 + 0.1 * r.y) * height : deep * (0.25 + 0.6 * r.stops);
        ctx.strokeStyle = `rgba(255, 176, 0, ${(0.95 * on).toFixed(3)})`;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(x + r.lean * 0.5 * long, y - long);
        ctx.stroke();
        if (!through) {
          ctx.fillStyle = `rgba(214, 130, 0, ${on.toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(x + r.lean * 0.5 * long, y - long, 2.6, 0, 6.3);
          ctx.fill();
        }
      }
      const dot = (x: number, y: number, r: number, fill: string, seen_: number) => {
        ctx.globalAlpha = seen_;
        ctx.fillStyle = fill;
        ctx.strokeStyle = 'rgba(255,255,255,0.9)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(x, y, r, 0, 6.3);
        ctx.fill();
        ctx.stroke();
        ctx.globalAlpha = 1;
      };
      floating.forEach((d) => {
        // mixed air carries them high up; still air keeps them in the lowest part
        const reach = height * (0.78 - 0.56 * shown.gather);
        const sway = calm.current ? 0 : Math.sin(s * 0.35 + d.turn) * 9 * (1 - 0.7 * shown.gather);
        const y = surface() - 0.05 * height - d.up * reach + (calm.current ? 0 : Math.sin(s * 0.27 + d.turn * 3) * 4);
        if (y > 0) dot(d.x * width + sway, y, size * 0.85, '#c79be8', 0.95);
      });
      washed.forEach((d) => {
        if (d.seen <= 0) return;
        const x = d.x * width;
        if (d.state === 'fall') {
          // it rides down on a drop
          ctx.strokeStyle = 'rgba(214, 232, 248, 0.85)';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(x + 2, d.y - size * 6);
          ctx.lineTo(x, d.y);
          ctx.stroke();
        } else {
          // on the ground it sends out rays until it has decayed
          const turn = calm.current ? 0.7 : Math.max(0, Math.sin(s * 2.1 + d.turn * 5)) ** 3;
          if (turn > 0.05 && d.state === 'ground') {
            ctx.strokeStyle = `rgba(255, 92, 220, ${(0.9 * turn).toFixed(3)})`;
            ctx.lineWidth = 1.6;
            const long = size * 6;
            ctx.beginPath();
            ctx.moveTo(x, d.y - size);
            ctx.lineTo(x + Math.sin(d.turn * 9) * 0.6 * long, d.y - size - long);
            ctx.stroke();
          }
        }
        dot(x, d.y, size * 1.15, '#d61fb4', d.seen);
      });
      if (wet > 0.01)
        if (falling === 'snow')
          for (const f of flakes) {
            const there = clamp((wet - f.when * 0.9) * 8);
            if (!there) continue;
            const y = (f.y + s * (0.05 + 0.12 * f.near)) % 1;
            const x = (f.x + Math.sin(s * 0.6 + f.y * 9) * 0.012 + 1) % 1;
            ctx.fillStyle = `rgba(255,255,255,${(there * 0.9).toFixed(2)})`;
            ctx.beginPath();
            ctx.arc(x * width, y * height, 1 + 2.6 * f.near, 0, 6.3);
            ctx.fill();
          }
        else
          for (const f of drops) {
            const there = clamp((wet - f.when * 0.92) * 8);
            if (!there) continue;
            const y = ((f.y + s * (1.1 + 0.9 * f.near)) % 1) * height * 1.1;
            const long = (10 + 22 * f.near) * (height / 480);
            const x = ((((f.x - y * 0.00012) % 1) + 1) % 1) * width;
            ctx.strokeStyle = `rgba(214, 232, 248, ${(there * (0.22 + 0.4 * f.near)).toFixed(2)})`;
            ctx.lineWidth = 0.7 + 0.9 * f.near;
            ctx.beginPath();
            ctx.moveTo(x, y);
            ctx.lineTo(x - long * 0.09, y + long);
            ctx.stroke();
          }
    };
    const step = (time: number) => {
      const gone = Math.min(100, time - last);
      last = time;
      paint(calm.current ? 4000 : time, gone, calm.current);
      frame = seen && !calm.current ? requestAnimationFrame(step) : 0;
    };
    wake.current = () => {
      if (frame || !seen) return;
      last = performance.now();
      frame = requestAnimationFrame(step);
    };
    // nothing is painted where nobody looks
    const watch = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver((e) => {
      seen = e.at(-1)!.isIntersecting;
      wake.current();
    });
    watch?.observe(el);
    paint(4000, 0, true);
    wake.current();
    return () => {
      watch?.disconnect();
      cancelAnimationFrame(frame);
      wake.current = () => {};
    };
  }, [width, height, falling]);

  return (
    <div aria-hidden="true" className={css.layer}>
      <Backdrop air={air} />
      <Instrument height={height} width={width} />
      <SnowInFront cm={air.snow} width={width} height={height} />
      <canvas ref={canvas} />
    </div>
  );
}

/** A probe on a tripod, a metre above the ground, as at the stations of the network. Its units are centimetres. */
function Instrument({ width, height }: { width: number; height: number }) {
  return (
    <svg className={css.layer} viewBox={`0 0 ${width} ${height}`}>
      <defs>
        <linearGradient id="radiation-probe" x1="0" x2="1">
          <stop offset="0" stopColor="#fdfdfd" />
          <stop offset="0.6" stopColor="#dfe4e8" />
          <stop offset="1" stopColor="#9aa5ae" />
        </linearGradient>
      </defs>
      <g transform={`translate(${INSTRUMENT.x * width} ${INSTRUMENT.y * height}) scale(${CM * height})`}>
        <ellipse cx="6" cy="1" rx="38" ry="5" fill="rgb(20 30 20 / 0.35)" />
        <path d="M0 -84L-27 0M0 -84L27 0M0 -90V-3" stroke="#59636b" strokeWidth="4" strokeLinecap="round" />
        <rect x="-10" y="-140" width="20" height="56" rx="9" fill="url(#radiation-probe)" stroke="#6d7880" />
        <rect x="-12" y="-88" width="24" height="8" rx="3" fill="#48535b" />
        <path d="M5 -84Q18 -42 12 0" stroke="#2c343a" strokeWidth="2" fill="none" />
      </g>
    </svg>
  );
}

/** The snow in front, cut open: it covers the instrument up to its depth, and a staff beside it says how deep. */
function SnowInFront({ cm, width, height }: { cm: number; width: number; height: number }) {
  if (cm <= 0) return null;
  const [foot, one, x] = [INSTRUMENT.y * height, CM * height, INSTRUMENT.x * width + 58 * CM * height];
  const top = foot - cm * one;
  const wave = Math.min(5, cm * one * 0.3);
  return (
    <svg className={css.layer} viewBox={`0 0 ${width} ${height}`}>
      <defs>
        <linearGradient id="radiation-snow" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="1" stopColor="#cfdeec" />
        </linearGradient>
      </defs>
      <path d={`M0 ${top}Q${width * 0.2} ${top - wave} ${width * 0.45} ${top}T${width} ${top}V${foot}H0Z`} fill="url(#radiation-snow)" opacity="0.87" />
      <path d={`M0 ${top}Q${width * 0.2} ${top - wave} ${width * 0.45} ${top}T${width} ${top}`} stroke="#a9bfd4" strokeWidth="1.5" fill="none" />
      <g className={css.staff}>
        <rect x={x - 3} y={foot - 150 * one} width="6" height={150 * one} fill="#fff" stroke="#6d7880" strokeWidth="0.8" />
        {[0, 50, 100].map((v) => (
          <rect key={v} x={x - 3} y={foot - (v + 25) * one} width="6" height={25 * one} fill="#c2302f" />
        ))}
        {[50, 100, 150].map((v) => (
          <text key={v} x={x + 8} y={foot - v * one + 4}>
            {v}
          </text>
        ))}
      </g>
      <path d={`M${x - 11} ${top}l-8 -5v10Z`} fill="#0e2230" />
    </svg>
  );
}
