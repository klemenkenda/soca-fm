// The hut in a photograph in which the snow rises to the measured depth (scripts/build_kredarica_scene.py). Everything
// that moves is drawn in one loop outside of React: the snow, the light, the flakes, and the person who stands on it.
import { useEffect, useRef, useState } from 'react';

import css from '../lake/lake.module.css';
import cloudsUrl from './clouds.webp';
import coverUrl from './cover.webp';
import holdUrl from './hold.webp';
import lightUrl from './light.webp';
import peakUrl from './peak.webp';
import roofUrl from './roof.webp';
import { LEVELS, pace } from './pace';
import own from './snow.module.css';
import skyUrl from './sky.webp';
import summerUrl from './summer.webp';
import { reach, weatherAround, type Measured, type Norms, type Weather } from './weather';
import type { Snow } from './data';

// as in the script: the picture is 800 wide, a metre is 21.3 of that, and the pole stands at 172
const [W, H, METRE, STEP] = [800, 416, 21.3, 3];
/** The snow is drawn this fine. */
const [PW, PH] = window.innerWidth < 760 ? [800, 416] : [1200, 624];
const POLE = 172;
const GROUND = 321.2;
const up = (cm: number) => (cm / 100) * METRE;
const clamp = (v: number) => Math.min(1, Math.max(0, v));
const smooth = (a: number, b: number, v: number) => {
  const t = clamp((v - a) / (b - a));
  return t * t * (3 - 2 * t);
};

/** Points and the cm of snow that cover each, those covered first in front, and where each centimetre begins. */
interface Order {
  at: Float32Array;
  points: Uint32Array;
  from: Uint32Array;
}
interface Cover {
  ground: Order;
  light: Uint8Array;
  wall: Uint8Array;
  mountain: Order;
  /** The mountain all white. */
  peak: Uint8ClampedArray;
}
const DEEP = 256 * STEP;
const sorted = (at: Float32Array): Order => {
  const [points, from] = [new Uint32Array(at.length), new Uint32Array(DEEP + 2)];
  for (const v of at) from[Math.floor(v) + 1]!++;
  for (let d = 1; d < from.length; d++) from[d]! += from[d - 1]!;
  const next = from.slice();
  for (let i = 0; i < at.length; i++) points[next[Math.floor(at[i]!)]!++] = i;
  return { at, points, from };
};
let loading: Promise<Cover> | undefined;
const pixels = (url: string) =>
  new Promise<Uint8ClampedArray>((done, fail) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      [c.width, c.height] = [PW, PH];
      const ctx = c.getContext('2d', { willReadFrequently: true });
      if (!ctx) return fail(new Error('no canvas'));
      ctx.drawImage(img, 0, 0, PW, PH);
      done(ctx.getImageData(0, 0, PW, PH).data);
    };
    img.onerror = () => fail(new Error('the snow of the picture did not load'));
    img.src = url;
  });
const load = () =>
  (loading ??= Promise.all([coverUrl, lightUrl, holdUrl, peakUrl].map(pixels)).then(([px, lit, hold, peak]) => {
    const n = PW * PH;
    const [at, up, light, wall] = [new Float32Array(n), new Float32Array(n), new Uint8Array(n), new Uint8Array(n)];
    for (let i = 0; i < n; i++) {
      at[i] = px![i * 4]! * STEP;
      light[i] = lit![i * 4]!;
      wall[i] = px![i * 4 + 2]!;
      // as in the script; the last ones are no rock, or rock that stays bare
      up[i] = hold![i * 4]! > 247 ? DEEP : 765 * (hold![i * 4]! / 255) ** 2;
    }
    return { ground: sorted(at), light, wall, mountain: sorted(up), peak: peak! };
  }));

/** The snow on the ground at a depth. Only points whose colour can have changed since the last one are touched. */
function paint({ ground, light, wall }: Cover, px: Uint8ClampedArray, last: number | null, depth: number) {
  const [a, b] = last === null ? [0, DEEP] : [Math.min(last, depth), Math.max(last, depth)];
  const first = ground.from[Math.max(0, Math.floor(a) - 260)]!;
  const end = ground.from[Math.min(DEEP, Math.ceil(b) + 6) + 1]!;
  for (let k = first; k < end; k++) {
    const i = ground.points[k]!;
    const over = depth - ground.at[i]!;
    const o = i * 4;
    if (over <= -4 || depth <= 0) {
      px[o + 3] = 0;
      continue;
    }
    // the shade of the wall on the snow before it
    const deep = Math.max(0, over);
    const s = light[i]! / 255 - (wall[i]! / 255) * (0.15 * Math.exp(-deep / 14) + 0.07 * Math.exp(-deep / 60));
    px[o] = (s * 1.24 - 0.2) * 255;
    px[o + 1] = (s * 1.08 - 0.045) * 255;
    px[o + 2] = (s * 0.72 + 0.305) * 255;
    px[o + 3] = Math.min(1, (over + 4) / 8) * 255;
  }
}

/** The snow on the mountain, whose points turn white slowly: over a third of the depth they need. */
function whiten({ mountain, peak }: Cover, px: Uint8ClampedArray, last: number | null, depth: number) {
  const [a, b] = last === null ? [0, DEEP - 1] : [Math.min(last, depth), Math.max(last, depth)];
  const first = mountain.from[Math.max(0, Math.floor((a - 8) / 1.35) - 1)]!;
  const end = mountain.from[Math.min(DEEP - 1, Math.ceil(b) + 1)]!;
  for (let k = first; k < end; k++) {
    const i = mountain.points[k]!;
    const at = mountain.at[i]!;
    const o = i * 4;
    px[o] = peak[o]!;
    px[o + 1] = peak[o + 1]!;
    px[o + 2] = peak[o + 2]!;
    px[o + 3] = depth <= 0 ? 0 : smooth(0, 1, (depth - at) / (at * 0.35 + 8)) * 255;
  }
}

const coverAt = (cover: Cover, x: number, y: number) => cover.ground.at[Math.floor((y * PH) / H) * PW + Math.floor((x * PW) / W)]!;

const random = (i: number, k: number) => Math.abs(Math.sin(i * 12.9898 + k * 78.233) * 43758.5453) % 1;
interface Flake {
  x: number;
  y: number;
  /** 0 far, small and slow; 1 near, large and blurred. */
  near: number;
  turn: number;
  /** How much must fall for this one to be there. */
  when: number;
}
const FLAKES: Flake[] = Array.from({ length: 760 }, (_, i) => ({ x: random(i, 1), y: random(i, 2), near: random(i, 3) ** 2.2, turn: random(i, 4) * 6.28, when: random(i, 5) }));
const SPARKS = Array.from({ length: 90 }, (_, i) => ({ x: Math.floor(random(i, 6) * W), y: Math.floor((0.42 + 0.58 * random(i, 7)) * H), turn: random(i, 8) * 6.28 }));
/** The eaves: from there it drips. */
const DROPS = Array.from({ length: 26 }, (_, i) => {
  const [x0, y0, x1, y1] = i % 3 ? [540, 279, 690, 301] : [362, 264, 426, 262];
  return { x: x0! + random(i, 9) * (x1! - x0!), y0, slope: (y1! - y0!) / (x1! - x0!), x0, late: random(i, 10) * 3, every: 1.6 + random(i, 11) * 2 };
});

/** One flake of each sharpness, drawn once. */
function sprites(): HTMLCanvasElement[] {
  return [0.25, 0.5, 0.95].map((soft) => {
    const c = document.createElement('canvas');
    c.width = c.height = 32;
    const ctx = c.getContext('2d');
    if (!ctx) return c;
    const g = ctx.createRadialGradient(16, 16, 0, 16, 16, 15);
    g.addColorStop(0, 'rgba(255,255,255,1)');
    g.addColorStop(1 - soft * 0.9, `rgba(255,255,255,${1 - soft * 0.45})`);
    g.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 32, 32);
    return c;
  });
}

/** What is in cm, and goes with the numbers; light and flakes take longer. */
const CM = new Set<keyof Weather>(['depth', 'peak', 'low', 'middle', 'high']);

export interface Props {
  snow: Snow;
  measured: Measured;
  index: number;
  /** Days a second while it plays, else null. */
  speed: number | null;
  still: boolean;
  width: number;
  height: number;
  /** What is usual at each place of the winter. */
  norms: Norms;
  /** What the signs at the pole say. Without a value there is no sign. */
  words: { here: string | null; usual: string | null; than: string | null; metre: (n: number) => string };
}

export function Hut({ snow, measured, index, speed, still, width, height, norms, words }: Props) {
  const scale = Math.max(height / H, width / W);
  // on a telephone the pole, the gable and a part of the roof
  const left = width / scale < W - 1 ? 1 : 0;
  const box = useRef<HTMLDivElement>(null);
  const clouds = useRef<HTMLImageElement>(null);
  const sun = useRef<HTMLDivElement>(null);
  const sky = useRef<HTMLImageElement>(null);
  const mountain = useRef<HTMLCanvasElement>(null);
  const band = useRef<SVGRectElement>(null);
  const median = useRef<SVGPathElement>(null);
  const metres = useRef<HTMLDivElement>(null);
  const sign = useRef<HTMLParagraphElement>(null);
  const usually = useRef<HTMLParagraphElement>(null);
  const roof = useRef<HTMLImageElement>(null);
  const ground = useRef<HTMLCanvasElement>(null);
  const air = useRef<HTMLCanvasElement>(null);
  const grey = useRef<HTMLDivElement>(null);
  const haze = useRef<HTMLDivElement>(null);
  const warm = useRef<HTMLDivElement>(null);
  const stands = useRef<SVGGElement>(null);
  const [cover, setCover] = useState<Cover | null>(null);
  useEffect(() => {
    let here = true;
    load().then((c) => here && setCover(c), () => {});
    return () => {
      here = false;
    };
  }, []);

  // what the loop goes towards; a new day only changes this
  const aim = useRef<Weather | null>(null);
  const live = useRef({ still, playing: speed !== null, wake: () => {} });
  const now = useRef<Weather | null>(null);
  useEffect(() => {
    const [near, far] = reach(speed);
    aim.current = weatherAround(snow, measured, norms, index, near, far);
    live.current.still = still;
    live.current.playing = speed !== null;
    live.current.wake();
  }, [snow, measured, norms, index, speed, still]);

  useEffect(() => {
    const ctx = ground.current?.getContext('2d');
    const flying = air.current?.getContext('2d');
    const far = mountain.current?.getContext('2d');
    const white = far && cover ? far.createImageData(PW, PH) : null;
    const image = ctx && cover ? ctx.createImageData(PW, PH) : null;
    const flakes = sprites();
    let drawn: number | null = null;
    let whitened: number | null = null;
    let turn = 0;
    let share: number = LEVELS[pace.level]!.flakes;
    let [frame, last, seen] = [0, 0, true];
    const show = (w: Weather, time: number) => {
      // the two snows take turns, so that a frame is never late
      const both = drawn === null || live.current.still || (w.depth === aim.current?.depth && w.peak === aim.current.peak);
      const { every, flakes: most } = LEVELS[pace.level]!;
      turn = (turn + 1) % every;
      // flakes come and go one by one, also when the level changes
      share += (most - share) * 0.05;
      if ((both || turn === 0) && ctx && cover && image && (drawn === null || Math.abs(drawn - w.depth) > 0.2 || (w.depth === 0) !== (drawn === 0))) {
        paint(cover, image.data, drawn, w.depth);
        ctx.putImageData(image, 0, 0);
        drawn = w.depth;
      }
      if ((both || turn === every >> 1) && far && cover && white && (whitened === null || Math.abs(whitened - w.peak) > 0.4 || (w.peak === 0) !== (whitened === 0))) {
        whiten(cover, white.data, whitened, w.peak);
        far.putImageData(white, 0, 0);
        whitened = w.peak;
      }
      if (box.current) box.current.dataset.cm = w.depth.toFixed(1);
      sky.current?.style.setProperty('opacity', smooth(0, 40, w.depth).toFixed(3));
      roof.current?.style.setProperty('opacity', w.roof.toFixed(3));
      stands.current?.setAttribute('transform', `translate(0 ${-up(w.depth)})`);
      band.current?.setAttribute('y', String(GROUND - up(w.high)));
      band.current?.setAttribute('height', String(Math.max(0.6, up(w.high - w.low))));
      median.current?.setAttribute('transform', `translate(0 ${-up(w.middle)})`);
      const y = (cm: number) => (GROUND - up(cm)) * scale;
      metres.current?.childNodes.forEach((n, k) => {
        (n as HTMLElement).style.opacity = Math.abs(y((k + 1) * 100) - y(w.depth)) < 20 ? '0' : '1';
      });
      sign.current?.style.setProperty('transform', `translate(0, ${y(w.depth)}px) translateY(-50%)`);
      usually.current?.style.setProperty('transform', `translate(-100%, ${y(w.middle)}px) translateY(-50%)`);
      const dull = clamp(1 - w.sun * 1.25);
      clouds.current?.style.setProperty('opacity', smooth(0.1, 0.75, dull).toFixed(3));
      const shines = smooth(0.25, 0.7, w.sun) * (1 - w.falling);
      sun.current?.style.setProperty('opacity', shines.toFixed(3));
      sun.current?.style.setProperty('transform', `translateY(${((1 - shines) * 5).toFixed(2)}%)`);
      grey.current?.style.setProperty('opacity', (0.2 * dull + 0.2 * w.falling).toFixed(3));
      haze.current?.style.setProperty('opacity', (0.66 * w.falling).toFixed(3));
      warm.current?.style.setProperty('opacity', (w.sun * (1 - 0.8 * w.falling)).toFixed(3));
      if (!flying || !air.current) return;
      const [cw, ch] = [air.current.width, air.current.height];
      const dense = cw / width;
      flying.clearRect(0, 0, cw, ch);
      const s = time / 1000;
      if (w.falling > 0.01) {
        const all = (width < 500 ? 330 : FLAKES.length) * share;
        for (let i = 0; i < all; i++) {
          const f = FLAKES[i]!;
          // each comes and goes by itself: more snow means more of them
          const there = smooth(f.when * 0.92, f.when * 0.92 + 0.12, w.falling) * Math.min(1, (all - i) / 12);
          if (there <= 0) continue;
          const speedOf = 0.045 + 0.15 * f.near;
          const y = (f.y + s * speedOf) % 1;
          const sway = Math.sin(s * (0.5 + 0.7 * f.near) + f.turn) * 0.012 + Math.sin(s * 1.7 + f.turn * 3) * 0.004;
          const x = (((f.x - s * (0.012 + 0.035 * f.near) + sway) % 1) + 1) % 1;
          const size = (3.2 + 12 * f.near) * Math.min(1, 0.45 + width / 1300) * dense * (0.8 + 0.4 * w.falling);
          flying.globalAlpha = there * (0.95 - 0.35 * f.near);
          flying.drawImage(flakes[f.near < 0.12 ? 0 : f.near < 0.5 ? 1 : 2]!, x * (cw + 20) - 10, y * (ch + 20) - 10, size, size);
        }
      }
      const glitter = w.sun * smooth(3, 20, w.depth) * (1 - w.falling);
      if (glitter > 0.05 && cover) {
        flying.fillStyle = '#fff';
        for (const p of SPARKS) {
          if (coverAt(cover, p.x, p.y) > w.depth - 12) continue;
          const a = Math.max(0, Math.sin(s * 1.1 + p.turn)) ** 14 * glitter;
          if (a < 0.03) continue;
          const [x, y, r] = [(p.x - left) * scale * dense, p.y * scale * dense, 3.4 * dense * a];
          flying.globalAlpha = a;
          flying.fillRect(x - r, y - 0.5 * dense, 2 * r, dense);
          flying.fillRect(x - 0.5 * dense, y - r, dense, 2 * r);
        }
      }
      if (w.thaw > 0.05) {
        flying.fillStyle = '#e8f4ff';
        for (const d of DROPS) {
          const t = ((s + d.late) % d.every) / 0.75;
          if (t > 1) continue;
          const from = d.y0! + (d.x - d.x0!) * d.slope;
          const y = from + 0.5 * 90 * t * t;
          const at = cover ? coverAt(cover, d.x, Math.min(H - 1, y)) : DEEP;
          if (at <= w.depth) continue;
          flying.globalAlpha = 0.85 * w.thaw;
          flying.fillRect((d.x - left) * scale * dense, y * scale * dense, 1.4 * dense, (2 + 5 * t) * dense);
        }
      }
      flying.globalAlpha = 1;
    };
    const step = (time: number) => {
      frame = 0;
      const [to, { still: calm, playing }] = [aim.current, live.current];
      if (!to) return;
      if (pace.frame(time - last)) size();
      const gone = Math.min(100, time - last);
      last = time;
      const w = (now.current ??= { ...to });
      let there = true;
      for (const k of ['depth', 'falling', 'sun', 'thaw', 'roof', 'peak', 'low', 'middle', 'high'] as const) {
        const slow = CM.has(k) ? (playing ? 70 : 170) : 420;
        const v = calm ? to[k] : to[k] + (w[k] - to[k]) * Math.exp(-gone / slow);
        const close = Math.abs(v - to[k]) < (CM.has(k) ? 0.3 : 0.004);
        w[k] = close ? to[k] : v;
        there &&= close;
      }
      show(w, calm ? 4000 : time);
      // it goes on while something is on its way or moves by itself
      const moves = !calm && (w.falling > 0.01 || w.thaw > 0.05 || (w.sun > 0.05 && w.depth > 3));
      if (seen && (!there || moves)) frame = requestAnimationFrame(step);
    };
    // only the sharpness of the flakes changes: the same frame draws them again
    const size = () => {
      if (!air.current) return;
      const dense = Math.min(LEVELS[pace.level]!.points, window.devicePixelRatio || 1);
      air.current.width = Math.round(width * dense);
      air.current.height = Math.round(height * dense);
    };
    size();
    const wake = () => {
      if (frame || !seen) return;
      last = performance.now();
      frame = requestAnimationFrame(step);
    };
    live.current.wake = wake;
    // nothing is drawn where nobody looks
    const watch = typeof IntersectionObserver === 'undefined' || !box.current ? null : new IntersectionObserver((e) => {
      const before = seen;
      seen = e.at(-1)!.isIntersecting;
      // what went on meanwhile is not played again
      if (seen && !before && aim.current) now.current = { ...aim.current };
      wake();
    });
    if (box.current) watch?.observe(box.current);
    wake();
    return () => {
      watch?.disconnect();
      cancelAnimationFrame(frame);
      frame = -1;
    };
  }, [cover, width, height, scale, left]);

  const y = (cm: number) => GROUND - up(cm);
  const x = (at: number) => (at - left) * scale;
  // as wide as a finger on every screen
  const thick = Math.max(9, 11 / scale);
  return (
    <div ref={box} className={own.hut} aria-hidden="true">
      <div className={own.stage} style={{ width: W * scale, height: H * scale, left: -left * scale }}>
        <img src={summerUrl} alt="" />
        <img ref={sky} src={skyUrl} alt="" style={{ opacity: 0 }} />
        <img ref={clouds} src={cloudsUrl} alt="" style={{ opacity: 0 }} />
        <div ref={sun} className={own.sun} style={{ opacity: 0 }} />
        <canvas ref={mountain} width={PW} height={PH} />
        <img ref={roof} src={roofUrl} alt="" style={{ opacity: 0 }} />
        <canvas ref={ground} width={PW} height={PH} />
        <div ref={warm} className={own.warm} style={{ opacity: 0 }} />
        <div ref={grey} className={own.grey} style={{ opacity: 0 }} />
        <div ref={haze} className={own.haze} style={{ opacity: 0 }} />
      </div>
      <canvas ref={air} className={css.floor} />
      <svg className={own.stage} style={{ width: W * scale, height: H * scale, left: -left * scale }} viewBox={`0 0 ${W} ${H}`}>
        <defs>
          <pattern id="snow-usual" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="5" height="5" fill="#fff" />
            <rect width="2" height="5" fill="#0b2a45" />
          </pattern>
        </defs>
        <rect x={POLE - thick / 2 - 1.2} y={y(700) - 1.2} width={thick + 2.4} height={up(700) + 2.4} fill="#fff" />
        {Array.from({ length: 14 }, (_, k) => (
          <rect key={k} x={POLE - thick / 2} y={y((k + 1) * 50)} width={thick} height={up(50)} fill={k % 2 ? '#fff' : '#c8371f'} stroke="#22303c" strokeWidth="0.700" />
        ))}
        {words.usual && (
          <g>
            <rect ref={band} x={POLE - thick / 2 - 11} width="7" fill="url(#snow-usual)" stroke="#0b2a45" strokeWidth="1.200" />
            <path ref={median} d={`M${POLE - thick / 2 - 16} ${GROUND}H${POLE + thick / 2 + 1}`} className={own.median} />
          </g>
        )}
        <g ref={stands} data-stands="">
          {words.here && <path d={`M${POLE - thick / 2 - 2} ${GROUND}H${POLE + thick / 2 + 7}`} stroke="#fff" strokeWidth="5" />}
          {words.here && <path d={`M${POLE - thick / 2 - 1} ${GROUND}H${POLE + thick / 2 + 8}`} stroke="#0b2a45" strokeWidth="2.600" />}
          <g transform={`translate(${POLE + 128} ${GROUND}) scale(0.473)`} strokeLinecap="round" fill="none">
            <path d="M-5 -2L-1 -38M7 -2L1 -38" stroke="#22303c" strokeWidth="7" />
            <path d="M0 -38V-58" stroke="#d2472f" strokeWidth="15" />
            <path d="M-5 -60L-17 -40M5 -60L17 -44" stroke="#d2472f" strokeWidth="5.500" />
            <circle cy="-71.500" r="7" fill="#e9b995" />
            <path d="M-7 -73A7 7 0 0 1 7 -73Z" fill="#2b5b94" />
          </g>
        </g>
      </svg>
      <div ref={metres}>
        {Array.from({ length: 7 }, (_, k) => (
          <span key={k} className={own.metre} style={{ left: x(POLE + thick / 2) + 4, top: y((k + 1) * 100) * scale }}>
            {words.metre(k + 1)}
          </span>
        ))}
      </div>
      {words.usual && (
        <p ref={usually} className={own.usual} style={{ left: x(POLE - thick / 2 - 18) }}>
          {words.usual}
          {words.than && <strong>{words.than}</strong>}
        </p>
      )}
      {words.here && (
        <p ref={sign} className={own.sign} style={{ left: x(POLE + thick / 2 + 8) }}>
          {words.here}
        </p>
      )}
    </div>
  );
}
