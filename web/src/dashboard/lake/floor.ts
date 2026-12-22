// The floor of the lake: one small picture that holds for every 10 m the level from which it is under water. Every
// outline of 70 years is drawn from it, here in the browser.
import { useEffect, useState } from 'react';

import grid from './floor.json';
import picture from './floor.png';

export interface Floor {
  w: number;
  h: number;
  /** cm; NaN outside the largest extent seen. */
  floods: Float32Array;
}
const { pixel_m: PIXEL, cm_per_step: STEP, outside: NEVER } = grid;

let loading: Promise<Floor> | undefined;
const load = () =>
  (loading ??= new Promise<Floor>((done, fail) => {
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      [c.width, c.height] = [img.width, img.height];
      const ctx = c.getContext('2d', { willReadFrequently: true });
      if (!ctx) return fail(new Error('no canvas'));
      ctx.drawImage(img, 0, 0);
      const px = ctx.getImageData(0, 0, img.width, img.height).data;
      const floods = new Float32Array(img.width * img.height);
      for (let i = 0; i < floods.length; i++) floods[i] = px[i * 4] === NEVER ? NaN : px[i * 4]! * STEP;
      done({ w: img.width, h: img.height, floods });
    };
    img.onerror = () => fail(new Error('the floor of the lake did not load'));
    img.src = picture;
  }));

export function useFloor(): Floor | null {
  const [floor, setFloor] = useState<Floor | null>(null);
  useEffect(() => {
    let here = true;
    load().then((f) => here && setFloor(f), () => {});
    return () => {
      here = false;
    };
  }, []);
  return floor;
}

/** How the floor is looked at: looking `turn` degrees east of north, pressed flat by `flat`. */
export interface View {
  width: number;
  height: number;
  /** Where the middle of the lake lies, as shares of the picture. */
  x: number;
  y: number;
  /** m in one point across. */
  scale: number;
  turn: number;
  flat: number;
  /** m after which what is far looks half as large; none for a plan. */
  depth: number;
}
/** The points of a picture that show the lake, with the level that floods each. Made once for a view. */
export interface Cast {
  view: View;
  at: Uint32Array;
  floods: Float32Array;
  far: Float32Array;
  /** 0 to 255: the edge of the lake is soft. */
  edge: Uint8Array;
  /** The level that floods each point of the whole picture, never outside the lake; not for a small picture. */
  all: Float32Array | null;
}
export function cast(floor: Floor, view: View): Cast {
  const { width, height } = view;
  const [sin, cos] = [Math.sin((-view.turn * Math.PI) / 180), Math.cos((view.turn * Math.PI) / 180)];
  // the middle of what is ever under water
  let [cx, cy, n] = [0, 0, 0];
  for (let i = 0; i < floor.floods.length; i += 7)
    if (!Number.isNaN(floor.floods[i])) {
      cx += i % floor.w;
      cy += Math.floor(i / floor.w);
      n++;
    }
  [cx, cy] = [cx / n, cy / n];
  const [at, floods, far, edge]: [number[], number[], number[], number[]] = [[], [], [], []];
  for (let py = 0; py < height; py++) {
    const flat = ((view.y * height - py) * view.scale) / view.flat;
    const v = Number.isFinite(view.depth) ? flat / (1 - flat / view.depth) : flat; // away from the eye
    if (v < -20_000 || v > 20_000) continue;
    const s = view.scale * (Number.isFinite(view.depth) ? 1 + v / view.depth : 1);
    for (let px = 0; px < width; px++) {
      const u = (px - view.x * width) * s;
      const gx = cx + (u * cos - v * sin) / PIXEL;
      const gy = cy - (u * sin + v * cos) / PIXEL;
      const [x0, y0] = [Math.floor(gx), Math.floor(gy)];
      if (x0 < 0 || y0 < 0 || x0 >= floor.w - 1 || y0 >= floor.h - 1) continue;
      // between the four around it, so that a shore is a line and not a staircase
      let [sum, weight] = [0, 0];
      for (let k = 0; k < 4; k++) {
        const f = floor.floods[(y0 + (k >> 1)) * floor.w + x0 + (k & 1)]!;
        if (Number.isNaN(f)) continue;
        const w = (k & 1 ? gx - x0 : 1 - gx + x0) * (k >> 1 ? gy - y0 : 1 - gy + y0);
        sum += f * w;
        weight += w;
      }
      if (weight < 0.25) continue;
      at.push(py * width + px);
      floods.push(sum / weight);
      far.push(v);
      edge.push(Math.min(255, (weight - 0.25) * 510));
    }
  }
  let all: Float32Array | null = null;
  if (width > 200) {
    all = new Float32Array(width * height).fill(Infinity);
    for (let k = 0; k < at.length; k++) all[at[k]!] = floods[k]!;
  }
  const most = far.reduce((a, b) => Math.max(a, b), -Infinity);
  const least = far.reduce((a, b) => Math.min(a, b), Infinity);
  return { view, at: Uint32Array.from(at), floods: Float32Array.from(floods), far: Float32Array.from(far, (v) => (v - least) / (most - least || 1)), edge: Uint8Array.from(edge), all };
}

export interface Water {
  /** cm; null: no level is known, so no water is drawn and the floor is grey. */
  level: number | null;
  /** The level may lie between these: what only the higher one floods is striped. */
  between?: [number, number] | null;
  /** Below this level nobody knows where the water lies: no outline, only loose specks over what is wet at it. */
  certain: number;
  /** How much of that is water, 0 to 1. */
  share: number;
}
/** The same speck at the same place in every picture. */
const speck = (i: number) => (((i * 2654435761) >>> 0) % 1000) / 1000;

/** Is this point the last one under water at a level, seen from a point or two away? */
function shore(all: Float32Array, i: number, width: number, level: number): boolean {
  if (all[i]! > level) return false;
  return [i - 1, i + 1, i - 2, i + 2, i - width, i + width].some((n) => !(all[n]! <= level));
}
const VIOLET = [92, 52, 190] as const;

export function paint(ctx: CanvasRenderingContext2D, c: Cast, water: Water) {
  const { width, height } = c.view;
  const image = ctx.createImageData(width, height);
  const px = image.data;
  const { level } = water;
  const sure = water.between ? water.between[0] : level;
  const most = water.between ? water.between[1] : level;
  const loose = level !== null && level < water.certain;
  // around a forecast two lines: the lowest and the highest shore that are expected; none where nobody knows the shore
  const lines = water.between && c.all ? water.between.map((v) => (v < water.certain ? null : v)) : null;
  for (let k = 0; k < c.at.length; k++) {
    const i = c.at[k]!;
    const f = c.floods[k]!;
    const far = c.far[k]!;
    const grain = (speck(i) - 0.5) * 10;
    // the dry floor: greener where water comes first
    const high = Math.min(1, Math.max(0, (f - 100) / 300));
    let r = 132 + 58 * high + grain;
    let g = 150 + 26 * high + grain;
    let b = 84 + 34 * high + grain;
    if (level === null) r = g = b = 158 + grain;
    else {
      // a shore of 6 cm, so that rising water does not jump
      let wet = Math.min(1, Math.max(0, ((loose ? water.certain : sure!) - f) / 6 + 0.5));
      const maybe = wet < 1 && water.between ? Math.min(1, Math.max(0, (most! - f) / 6 + 0.5)) : 0;
      if (maybe > wet && (i % width + Math.floor(i / width)) % 9 < 4) wet = Math.max(wet, 0.72 * maybe);
      // specks of 3 points, the same whatever the day
      if (loose) wet *= speck(Math.floor((i % width) / 3) * 7919 + Math.floor(i / width / 2)) < water.share ? 0.8 : 0;
      if (wet > 0) {
        const deep = Math.min(1, Math.max(0, ((loose ? water.certain : level) - f) / 260));
        const sky = 26 * far;
        r += (112 - 88 * deep + sky - r) * wet;
        g += (190 - 92 * deep + sky * 0.8 - g) * wet;
        b += (214 - 62 * deep + sky * 0.5 - b) * wet;
      }
    }
    if (lines) {
      const [low, high] = lines;
      const dash = (i % width + Math.floor(i / width)) % 12 < 7;
      if ((low != null && shore(c.all!, i, width, low)) || (dash && high != null && shore(c.all!, i, width, high))) [r, g, b] = VIOLET;
    }
    const o = i * 4;
    px[o] = r;
    px[o + 1] = g;
    px[o + 2] = b;
    px[o + 3] = c.edge[k]!;
  }
  ctx.putImageData(image, 0, 0);
}
