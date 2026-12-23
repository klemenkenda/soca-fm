// The valley under Nanos. The measured wind moves it; all that moves is painted in one loop outside of React.
import { useEffect, useRef } from 'react';

import { clamp, daylight, sunAt } from '../radiation/air';
import css from './burja.module.css';
import { cap, grass, HEIGHT, leaves, lorry, now, puff, road, sky, sock, tree, village, WIDTH, type Weather } from './land';
import nanos from './nanos.webp';
import { grow } from './tree';

const TREES = [
  { x: 330, y: 652, own: 5, branches: grow(77, 268) },
  { x: 1476, y: 628, own: 9, branches: grow(4242, 176, 5) },
  { x: 90, y: 612, own: 13, branches: grow(977, 150, 5) },
];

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
    // the picture covers the frame; where it is cut, the side with the mountain and the wind sock stays
    const scale = Math.max(width / WIDTH, height / HEIGHT);
    const left = (WIDTH - width / scale) * 0.72;
    const right = left + width / scale;
    const top = HEIGHT - height / scale;
    const sprite = puff();
    const places = TREES.map((k) => new Float64Array(k.branches.length * 3));
    const land = new Image();
    let [frame, last, seen] = [0, performance.now(), true];
    let [t, moved, blown, drive] = [20, 0.3, 0, 1050];
    let w = aim.current;

    const paint = () => {
      const { speed, side, push, cloud } = now(w, t, still);
      const day = daylight(w.time);
      const low = day * (1 - clamp(Math.abs(sunAt(w.time).height) * 5));
      g.setTransform(scale * dense, 0, 0, scale * dense, -left * scale * dense, -top * scale * dense);
      sky(g, day, low, left, right);
      cap(g, sprite, cloud, moved, day, false);
      if (land.complete && land.naturalWidth) g.drawImage(land, 0, 0, WIDTH, HEIGHT);
      cap(g, sprite, cloud, moved, day, true);
      village(g);
      road(g, left, right);
      lorry(g, drive, side * push * 0.05 * (0.6 + 0.4 * Math.sin(t * 6)), drive / 8);
      TREES.forEach((k, i) => k.x > left - 120 && tree(g, k.branches, places[i]!, k.x, k.y, push, side, t, k.own));
      sock(g, 1250, 668, speed, side, t);
      leaves(g, blown, speed, side, left, right, t);
      grass(g, left, right, push, side, t);
      if (day < 1) {
        g.save();
        g.globalCompositeOperation = 'multiply';
        g.fillStyle = `rgba(16,28,62,${0.8 * (1 - day)})`;
        g.fillRect(left, top, right - left, HEIGHT - top);
        g.restore();
        if (day < 0.5) lights(g, drive);
      }
    };
    const step = (ms: number) => {
      const s = Math.min(0.1, (ms - last) / 1000);
      last = ms;
      const [to, k] = [aim.current, Math.min(1, s * 5)];
      // smooth between two readings; the direction turns the short way
      const turn = ((((to.from - w.from) % 360) + 540) % 360) - 180;
      w = { mean: w.mean + (to.mean - w.mean) * k, gust: w.gust + (to.gust - w.gust) * k, from: w.from + turn * k, time: to.time };
      const { speed } = now(w, t, false);
      t += s;
      moved += s * (0.03 + speed * 0.004);
      blown += s * speed * 34;
      drive = drive > right + 120 ? left - 160 : drive + s * 72;
      paint();
      frame = requestAnimationFrame(step);
    };
    const start = () => {
      cancelAnimationFrame(frame);
      last = performance.now();
      if (still) {
        w = aim.current;
        paint();
      } else if (seen) frame = requestAnimationFrame(step);
    };
    wake.current = () => still && start();
    land.onload = () => still && start();
    land.src = nanos;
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

/** The lit windows of the village and the lamps of the lorry, over the dark. */
function lights(g: CanvasRenderingContext2D, lorryAt: number) {
  const beam = g.createLinearGradient(lorryAt + 72, 0, lorryAt + 220, 0);
  beam.addColorStop(0, 'rgba(255,240,190,0.6)');
  beam.addColorStop(1, 'rgba(255,240,190,0)');
  g.fillStyle = beam;
  g.beginPath();
  g.moveTo(lorryAt + 72, 558);
  g.lineTo(lorryAt + 220, 545);
  g.lineTo(lorryAt + 220, 584);
  g.lineTo(lorryAt + 72, 565);
  g.fill();
  g.fillStyle = '#ffd68a';
  for (const [x, y] of [[911, 444], [918, 444], [978, 442], [1058, 447], [1124, 447], [1131, 447], [1166, 445], [1198, 451], [876, 453]] as const) g.fillRect(x, y, 3, 4);
}
