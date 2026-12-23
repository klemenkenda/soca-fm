// The basin from above Golovec. The painted land is still; haze, light, rain, smoke and lamps follow the measurements.
import { useEffect, useRef } from 'react';

import { puff, sky } from '../burja/land';
import { clamp, daylight, sunAt } from '../radiation/air';
import css from './basin.module.css';
import depthPicture from './depth.png';
import { clearness, cover, depthOf, lay, lid, reach, type Depth, type Weather } from './haze';
import land from './land.webp';

export const [WIDTH, HEIGHT] = [1600, 720];
/** Where the stations stand in the picture, as the script prints it. */
export const SPOTS = { mountain: { x: 931, y: 198 }, city: { x: 652, y: 454 } };
/** The picture covers the frame; where it is cut, both stations stay. */
export function frameOf(width: number, height: number) {
  const scale = Math.max(width / WIDTH, height / HEIGHT);
  return { scale, left: Math.min(WIDTH - width / scale, Math.max(0, 790 - width / scale / 2)), top: Math.min(HEIGHT - height / scale, 60) };
}
const random = (i: number, k: number) => Math.abs(Math.sin(i * 12.9898 + k * 78.233) * 43758.5453) % 1;
// chimneys: where they stand, how far they are in metres, and their size
const SMOKE = [{ x: 1190, y: 452, away: 5400, big: 1.25 }, { x: 420, y: 512, away: 4600, big: 0.6 }, { x: 860, y: 430, away: 6600, big: 0.55 }];
const FOCUS = 1840; // of the painted picture, in its points

export function Place({ weather, still, width, height }: { weather: Weather; still: boolean; width: number; height: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const aim = useRef(weather);
  const wake = useRef(() => {});
  useEffect(() => {
    aim.current = weather;
    wake.current();
  }, [weather]);

  useEffect(() => {
    const el = canvas.current;
    const g = el?.getContext('2d');
    if (!el || !g) return;
    const dense = Math.min(1.5, window.devicePixelRatio || 1);
    [el.width, el.height] = [Math.round(width * dense), Math.round(height * dense)];
    const { scale, left, top } = frameOf(width, height);
    const [right, bottom] = [left + width / scale, top + height / scale];
    const picture = new Image();
    const deep = new Image();
    const small = document.createElement('canvas');
    const sprite = puff();
    const [shadow, glow] = [document.createElement('canvas'), document.createElement('canvas')];
    let depth: Depth | null = null;
    let haze: ImageData | null = null;
    let lamps: { x: number; y: number; high: number; away: number; own: number }[] = [];
    let [frame, last, seen, laid, t] = [0, performance.now(), true, -1, 40];
    let w = aim.current;

    const read = () => {
      const k = deep.naturalWidth;
      [small.width, small.height] = [k, deep.naturalHeight];
      const s = small.getContext('2d', { willReadFrequently: true });
      if (!s || !k) return;
      s.drawImage(deep, 0, 0);
      depth = depthOf(s.getImageData(0, 0, k, small.height).data, k, small.height);
      haze = s.createImageData(k, small.height);
      const some = [];
      for (let i = 0; i < 30_000 && some.length < 1500; i++) {
        const [x, y] = [Math.floor(random(i, 1) * k), Math.floor(random(i, 2) * small.height)];
        const at = y * k + x;
        const far = depth.away[at]!;
        if (depth.high[at]! > 0 && depth.high[at]! < 330 && far > 2200 && far < 26_000 && (far < 8800 || random(i, 3) < 0.16)) some.push({ x: (x / k) * WIDTH, y: (y / small.height) * HEIGHT, high: depth.high[at]!, away: far, own: random(i, 4) });
      }
      lamps = some;
    };
    /** The shape of the land in one colour, for the night and for the glow. */
    const shape = (c: HTMLCanvasElement, fill: (s: CanvasRenderingContext2D) => string | CanvasGradient) => {
      [c.width, c.height] = [WIDTH / 2, HEIGHT / 2];
      const s = c.getContext('2d');
      if (!s) return;
      s.drawImage(picture, 0, 0, c.width, c.height);
      s.globalCompositeOperation = 'source-in';
      s.fillStyle = fill(s);
      s.fillRect(0, 0, c.width, c.height);
    };
    const paint = (now: number) => {
      const day = daylight(w.time);
      const low = day * (1 - clamp(Math.abs(sunAt(w.time).height) * 5));
      const wet = clamp(w.rain / 1.2);
      const [layer, clear] = [reach(w), clearness(w)];
      g.setTransform(scale * dense, 0, 0, scale * dense, -left * scale * dense, -top * scale * dense);
      sky(g, day, low * (1 - wet), left, right);
      if (wet > 0) {
        // under rain the sky is closed
        g.fillStyle = `rgba(${40 + 128 * day},${46 + 130 * day},${58 + 128 * day},${0.92 * Math.min(1, wet * 3)})`;
        g.fillRect(left, 0, right - left, 420);
      }
      if (picture.complete && picture.naturalWidth) g.drawImage(picture, 0, 0, WIDTH, HEIGHT);
      if (day < 1) {
        g.globalAlpha = 0.74 * (1 - day);
        g.drawImage(shadow, 0, 0, WIDTH, HEIGHT);
        g.globalAlpha = 1;
      }
      if (low > 0.05 && wet < 0.2) {
        // the mountains in the first and the last sun
        g.save();
        g.globalCompositeOperation = 'soft-light';
        g.globalAlpha = 0.75 * low;
        g.drawImage(glow, 0, 0, WIDTH, HEIGHT);
        g.restore();
      }
      // the haze changes slowly: it is laid ten times a second, and drawn in every frame
      if (depth && haze && (laid < 0 || now - laid > 100 || still)) {
        lay(depth, w, day, t * 0.12, haze.data);
        small.getContext('2d')?.putImageData(haze, 0, 0);
        laid = now;
      }
      if (day < 0.75) {
        // the lamps of the city light the haze from below
        const s = g.createRadialGradient(700, 470, 20, 700, 470, 620);
        s.addColorStop(0, `rgba(255,176,96,${0.2 * (1 - day / 0.75) * (0.5 + 0.5 * lid(w))})`);
        s.addColorStop(1, 'rgba(255,176,96,0)');
        g.save();
        g.translate(0, 330);
        g.scale(1, 0.3);
        g.fillStyle = s;
        g.fillRect(left, -400, right - left, 1700);
        g.restore();
      }
      if (haze) {
        g.imageSmoothingEnabled = true;
        g.imageSmoothingQuality = 'high';
        g.drawImage(small, 0, 0, WIDTH, HEIGHT);
      }
      if (day < 0.75) {
        for (const l of lamps) {
          const through = 1 - 0.7 * cover(l.high, l.away, layer, clear);
          g.globalAlpha = (1 - day / 0.75) * through * (0.6 + 0.4 * l.own);
          g.fillStyle = l.own > 0.7 ? '#fff0cf' : '#ffc873';
          const size = clamp(4200 / l.away) * 2.6 + 1;
          g.fillRect(l.x, l.y, size, size);
        }
        g.globalAlpha = 1;
      }
      // smoke rises until the lid stops it, and then spreads under it
      const held = lid(w);
      for (const c of SMOKE) {
        if (c.x < left - 80 || c.x > right + 80) continue;
        const metre = FOCUS / c.away;
        const rise = (110 + (layer - 300) * 0.55) * metre;
        for (let i = 0; i < 26; i++) {
          const age = (i / 26 + t * 0.045) % 1;
          const up = held > 0.35 ? Math.min(1, age * 2.6) : age;
          const lean = (age * (14 + 46 * w.wind) + (held > 0.35 ? Math.max(0, age - 0.38) * 90 : 0)) * metre * 3;
          const size = c.big * (3 + 22 * age) * (1 + 0.6 * held * age);
          g.globalAlpha = 0.42 * (1 - age) * Math.min(1, age * 12) * (0.12 + 0.88 * day) * (1 - 0.6 * wet);
          const [wide, tall] = [size * (1.5 + held * age), size * (1.5 - 0.6 * held * age)];
          g.drawImage(sprite, c.x + lean - wide, c.y - rise * (up - 0.22 * up * up) - tall, 2 * wide, 2 * tall);
        }
      }
      g.globalAlpha = 1;
      if (w.rain > 0.1) {
        g.strokeStyle = `rgba(225,235,245,${0.1 + 0.22 * wet})`;
        g.lineWidth = 1.1;
        g.beginPath();
        for (let i = 0; i < 90 + 320 * wet; i++) {
          const x = left + random(i, 5) * (right - left);
          const y = top + ((random(i, 6) + t * (0.9 + 0.4 * random(i, 7))) % 1) * (bottom - top);
          g.moveTo(x, y);
          g.lineTo(x + 0.8 * w.wind, y + 15);
        }
        g.stroke();
      }
    };
    const step = (ms: number) => {
      const s = Math.min(0.1, (ms - last) / 1000);
      last = ms;
      const [to, k] = [aim.current, Math.min(1, s * 4)];
      const go = (a: number, b: number) => a + (b - a) * k;
      // the dust and the air go smoothly from one hour to the next, also when the reader jumps
      w = { city: go(w.city, to.city), hill: go(w.hill, to.hill), mountain: go(w.mountain, to.mountain), wind: go(w.wind, to.wind), rain: go(w.rain, to.rain), pm10: go(w.pm10, to.pm10), known: to.known, time: to.time };
      t += s;
      paint(ms);
      frame = requestAnimationFrame(step);
    };
    const start = () => {
      cancelAnimationFrame(frame);
      last = performance.now();
      if (still) {
        w = aim.current;
        paint(last);
      } else if (seen) frame = requestAnimationFrame(step);
    };
    wake.current = () => still && start();
    picture.onload = () => {
      shape(shadow, () => 'rgb(10,18,40)');
      shape(glow, (s) => {
        const k = s.createLinearGradient(0, 80, 0, 145);
        k.addColorStop(0, 'rgb(255,140,70)');
        k.addColorStop(1, 'rgba(255,140,70,0)');
        return k;
      });
      if (still) start();
    };
    deep.onload = () => {
      read();
      if (still) start();
    };
    picture.src = land;
    deep.src = depthPicture;
    // nothing is painted while the picture is out of sight
    const watch = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(([e]) => {
      seen = !!e?.isIntersecting;
      start();
    });
    watch?.observe(el);
    start();
    return () => {
      watch?.disconnect();
      cancelAnimationFrame(frame);
      wake.current = () => {};
    };
  }, [width, height, still]);

  return <canvas ref={canvas} aria-hidden="true" className={css.canvas} />;
}
