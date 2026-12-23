// The rain of the day as falling drops around each measuring station: as many as it measured in that half hour. Nothing
// is drawn between the stations, because nothing was measured there.
import { useEffect, useRef, type RefObject } from 'react';

import { HEIGHT, project, WIDTH } from '../../overview/geo';
import css from './demo.module.css';
import type { DemoDay } from './run';

const MOST = 36; // drops a station
const EACH_MM = 1; // a drop stands for so much in the half hour
const REACH = 19; // units of the map around the station
const FALL = 26;

const drops = Array.from({ length: MOST }, (_, i) => {
  const angle = i * 2.399963; // evenly over a disc
  const r = REACH * Math.sqrt((i + 0.5) / MOST);
  return { x: r * Math.cos(angle), y: r * Math.sin(angle), phase: (i * 0.618034) % 1 };
});

/** `minute`: the minute of the day now shown. `still`: less motion was asked for; the drops then hang. */
export function Rain({ rain, minute, still }: { rain: DemoDay['rain']; minute: RefObject<number>; still: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const el = canvas.current;
    const g = el?.getContext?.('2d');
    if (!el || !g) return;
    const at = rain.map((s) => ({ xy: project(s.lon, s.lat), mm: s.mm }));
    let frame = 0;
    let shown = -1;
    let colour = '';
    const draw = (now: number) => {
      frame = requestAnimationFrame(draw);
      const half = Math.floor(minute.current / 30);
      if (still && half === shown) return;
      if (half !== shown) colour = getComputedStyle(el).color;
      shown = half;
      const w = Math.round(el.clientWidth * Math.min(window.devicePixelRatio, 1.5));
      if (el.width !== w) {
        el.width = w;
        el.height = Math.round((w * HEIGHT) / WIDTH);
      }
      const k = el.width / WIDTH;
      g.setTransform(k, 0, 0, k, 0, 0);
      g.clearRect(0, 0, WIDTH, HEIGHT);
      g.strokeStyle = colour;
      g.lineWidth = 1.7;
      g.lineCap = 'round';
      g.beginPath();
      for (const s of at) {
        const mm = s.mm[half] ?? 0;
        const n = mm <= 0 ? 0 : Math.min(MOST, Math.ceil(mm / EACH_MM));
        for (let i = 0; i < n; i++) {
          const d = drops[i]!;
          const f = still ? d.phase : (now / 900 + d.phase) % 1;
          const x = s.xy[0] + d.x - f * 4;
          const y = s.xy[1] + d.y + (f - 0.5) * FALL;
          g.moveTo(x, y);
          g.lineTo(x - 1.2, y + 7);
        }
      }
      g.stroke();
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [rain, minute, still]);
  return <canvas ref={canvas} className={css.rain} aria-hidden="true" />;
}
