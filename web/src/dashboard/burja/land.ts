// The places in the painted picture (scripts/build_burja_scene.py), in its own points, and what is painted into it.
import { clamp } from '../radiation/air';
import { across, burjaness, kmh, swell } from './wind';
import { stand, type Branch } from './tree';

export const [WIDTH, HEIGHT] = [1600, 720];
/** The outline of the ridge, every 5 % of the width, as the script prints it. */
const RIDGE = [0.519, 0.51, 0.514, 0.515, 0.51, 0.504, 0.507, 0.497, 0.508, 0.49, 0.432, 0.365, 0.321, 0.31, 0.283, 0.228, 0.199, 0.175, 0.146, 0.113, 0.085];
export function ridge(x: number): number {
  const at = clamp(x / WIDTH) * (RIDGE.length - 1);
  const i = Math.min(RIDGE.length - 2, Math.floor(at));
  return (RIDGE[i]! + (RIDGE[i + 1]! - RIDGE[i]!) * (at - i)) * HEIGHT;
}

export interface Weather {
  /** m/s */
  mean: number;
  gust: number;
  /** Degrees the wind comes from. */
  from: number;
  /** Milliseconds UTC, for the light. */
  time: number;
}

type Ctx = CanvasRenderingContext2D;
export const random = (i: number, k: number) => Math.abs(Math.sin(i * 12.9898 + k * 78.233) * 43758.5453) % 1;
const TAU = Math.PI * 2;

/** One soft puff, painted once and then only copied. */
export function puff(): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  if (g) {
    const r = g.createRadialGradient(64, 64, 4, 64, 64, 64);
    r.addColorStop(0, 'rgba(255,255,255,0.85)');
    r.addColorStop(0.45, 'rgba(250,252,255,0.45)');
    r.addColorStop(1, 'rgba(245,249,255,0)');
    g.fillStyle = r;
    g.fillRect(0, 0, 128, 128);
  }
  return c;
}

export function sky(g: Ctx, day: number, low: number, from: number, to: number) {
  const s = g.createLinearGradient(0, 0, 0, 400);
  const mix = (a: number[], b: number[]) => `rgb(${a.map((v, i) => Math.round(v + (b[i]! - v) * day)).join(',')})`;
  s.addColorStop(0, mix([9, 19, 43], [62, 125, 194]));
  s.addColorStop(1, mix([34, 52, 86], [184, 213, 238]));
  g.fillStyle = s;
  g.fillRect(from, 0, to - from, 420);
  if (low > 0.02) {
    const d = g.createLinearGradient(0, 120, 0, 380);
    d.addColorStop(0, 'rgba(255,180,110,0)');
    d.addColorStop(1, `rgba(255,170,100,${0.7 * low})`);
    g.fillStyle = d;
    g.fillRect(from, 100, to - from, 320);
  }
}

/** The cap on the ridge: it lies along the edge, comes over it with the wind and is gone a little way down. */
export function cap(g: Ctx, sprite: HTMLCanvasElement, much: number, moved: number, light: number, front: boolean) {
  if (much < 0.02) return;
  const many = 120;
  for (let i = front ? 1 : 0; i < many; i += 2) {
    const turn = (random(i, 3) + moved * (0.7 + 0.6 * random(i, 4))) % 1;
    const x = 640 + 1010 * random(i, 1) - (front ? 70 * turn : 0);
    const edge = ridge(x);
    const size = (90 + 120 * random(i, 2)) * (0.55 + 0.45 * much) * (0.65 + 0.35 * clamp((x - 640) / 500));
    const y = front ? edge - 16 + 74 * turn * (0.5 + 0.5 * much) : edge - 8 - 34 * random(i, 5) * much;
    g.globalAlpha = much * (front ? Math.sin(Math.PI * Math.min(1, turn * 1.05)) * 0.62 : 0.85) * (0.25 + 0.75 * light);
    g.drawImage(sprite, x - size, y - size * 0.32, size * 2, size * 0.72);
  }
  g.globalAlpha = 1;
}

const HOUSES = [[905, 452, 30], [940, 457, 26], [972, 451, 34], [1052, 455, 30], [1088, 450, 26], [1118, 457, 34], [1160, 452, 28], [1192, 458, 30], [870, 459, 24], [1014, 461, 24], [1230, 455, 24]] as const;
/** A village with a church at the foot of the mountain. It stands for Podnanos and is no portrait of it. */
export function village(g: Ctx) {
  const wall = (x: number, y: number, w: number, h: number) => {
    g.fillStyle = '#d9d0bd';
    g.fillRect(x, y - h, w, h);
    g.fillStyle = 'rgba(70,58,48,0.32)';
    g.fillRect(x + w * 0.68, y - h, w * 0.32, h);
  };
  const windows = (x: number, y: number, n: number, gap: number) => {
    g.fillStyle = '#5c5a58';
    for (let k = 0; k < n; k++) g.fillRect(x + k * gap, y, 2.6, 3.6);
  };
  const roof = (x: number, y: number, w: number, h: number) => {
    g.fillStyle = '#9a5238';
    g.beginPath();
    g.moveTo(x - 2, y);
    g.lineTo(x + w * 0.16, y - h);
    g.lineTo(x + w * 0.84, y - h);
    g.lineTo(x + w + 2, y);
    g.fill();
  };
  // the church, behind the houses
  wall(1010, 455, 40, 21);
  roof(1010, 434, 40, 11);
  wall(996, 455, 14, 47);
  g.fillStyle = '#6d4a3c';
  g.beginPath();
  g.moveTo(994, 408);
  g.lineTo(1003, 384);
  g.lineTo(1012, 408);
  g.fill();
  g.fillStyle = '#3e3a38';
  g.fillRect(1001, 413, 4, 7);
  for (const [x, y, w] of HOUSES) {
    wall(x, y, w, w * 0.42);
    roof(x, y - w * 0.42, w, w * 0.26);
    windows(x + 5, y - w * 0.3, w > 28 ? 3 : 2, 7);
  }
}

/** The road, and on it a lorry that sways with the gusts. `at` 0 to 1 is its way across. */
export function road(g: Ctx, from: number, to: number) {
  const y = 566;
  g.fillStyle = '#5d6063';
  g.beginPath();
  g.moveTo(from, y - 5);
  g.quadraticCurveTo(800, y - 11, to, y + 3);
  g.lineTo(to, y + 27);
  g.quadraticCurveTo(800, y + 11, from, y + 17);
  g.fill();
  g.strokeStyle = 'rgba(235,235,230,0.85)';
  g.lineWidth = 1.6;
  g.setLineDash([22, 18]);
  g.beginPath();
  g.moveTo(from, y + 6);
  g.quadraticCurveTo(800, y, to, y + 15);
  g.stroke();
  g.setLineDash([]);
}
export function lorry(g: Ctx, x: number, tilt: number, rolled: number) {
  g.save();
  g.translate(x, 575);
  g.fillStyle = 'rgba(20,24,28,0.35)';
  g.beginPath();
  g.ellipse(0, 1, 82, 5, 0, 0, TAU);
  g.fill();
  g.save();
  g.rotate(tilt);
  g.fillStyle = '#e9ecee';
  g.fillRect(-78, -58, 112, 46);
  g.fillStyle = 'rgba(40,60,80,0.16)';
  for (let k = 0; k < 11; k++) g.fillRect(-73 + k * 10, -58, 2, 46);
  g.fillStyle = '#25608c';
  g.fillRect(-78, -30, 112, 7);
  g.fillStyle = '#34393d';
  g.fillRect(-78, -12, 150, 5);
  g.fillStyle = '#b8442f';
  g.beginPath();
  g.moveTo(39, -12);
  g.lineTo(39, -50);
  g.lineTo(62, -50);
  g.quadraticCurveTo(72, -36, 73, -12);
  g.fill();
  g.fillStyle = '#28414f';
  g.beginPath();
  g.moveTo(51, -45);
  g.lineTo(61, -45);
  g.quadraticCurveTo(67, -36, 69, -29);
  g.lineTo(51, -29);
  g.fill();
  g.restore();
  for (const w of [-62, -44, -26, 54]) {
    g.fillStyle = '#1d2022';
    g.beginPath();
    g.arc(w, -7, 8.5, 0, TAU);
    g.fill();
    g.strokeStyle = '#9aa1a6';
    g.lineWidth = 2;
    g.beginPath();
    g.arc(w, -7, 4, rolled, rolled + 4.6);
    g.stroke();
  }
  g.restore();
}

/** The wind sock: it hangs in a calm and stands straight out from about 15 knots on, as real ones do. */
export function sock(g: Ctx, x: number, y: number, speed: number, side: number, t: number) {
  g.strokeStyle = '#e8eaec';
  g.lineWidth = 5;
  g.beginPath();
  g.moveTo(x, y);
  g.lineTo(x, y - 214);
  g.stroke();
  const lift = clamp(speed / 7.7) ** 1.3;
  const flutter = Math.min(1, speed / 12);
  const way = side < 0 ? -1 : 1;
  const long = 0.45 + 0.55 * Math.abs(side); // seen partly from its end when it points to us
  let [px, py] = [x, y - 208];
  let wide = 17;
  for (let k = 0; k < 5; k++) {
    const down = (1 - lift) * 1.45 + 0.05 * k * (1 - lift) + flutter * 0.1 * (k + 1) * 0.6 * Math.sin(t * (7 + speed * 0.5) - k * 1.1);
    const [nx, ny] = [px + way * Math.cos(down) * 25 * (lift < 0.2 ? 1 : long), py + Math.sin(down) * 25];
    const thin = wide - 2.1;
    const [ox, oy] = [-(ny - py) / 25, (nx - px) / 25];
    const fix = Math.hypot(ox, oy) || 1;
    const q = g.createLinearGradient(px + (ox / fix) * wide, py + (oy / fix) * wide, px - (ox / fix) * wide, py - (oy / fix) * wide);
    q.addColorStop(way < 0 ? 0 : 1, k % 2 ? '#fdfcf8' : '#ff7a2c');
    q.addColorStop(way < 0 ? 1 : 0, k % 2 ? '#c3c6c9' : '#b8420e');
    g.fillStyle = q;
    g.beginPath();
    g.moveTo(px + (ox / fix) * wide, py + (oy / fix) * wide);
    g.lineTo(nx + (ox / fix) * thin, ny + (oy / fix) * thin);
    g.lineTo(nx - (ox / fix) * thin, ny - (oy / fix) * thin);
    g.lineTo(px - (ox / fix) * wide, py - (oy / fix) * wide);
    g.fill();
    [px, py, wide] = [nx, ny, thin];
  }
  g.fillStyle = '#3b4146';
  g.beginPath();
  g.arc(x, y - 214, 4, 0, TAU);
  g.fill();
}

export function tree(g: Ctx, branches: readonly Branch[], places: Float64Array, x: number, y: number, push: number, side: number, t: number, own: number) {
  stand(branches, push, side, (i) => Math.sin(t * (3 + random(i, own) * 5) + random(i, own + 1) * TAU), places);
  g.save();
  g.translate(x, y);
  g.lineCap = 'round';
  g.strokeStyle = '#4a3d31';
  let width = 0;
  for (let i = 0; i < branches.length; i++) {
    const b = branches[i]!;
    // one stroke for all branches of a width
    if (b.width !== width) {
      if (i) g.stroke();
      width = b.width;
      g.lineWidth = width;
      g.beginPath();
    }
    const p = b.parent * 3;
    g.moveTo(b.parent < 0 ? 0 : places[p]!, b.parent < 0 ? 6 : places[p + 1]!);
    g.lineTo(places[i * 3]!, places[i * 3 + 1]!);
  }
  g.stroke();
  g.restore();
}

/** Grass in front, that lies down with the wind. */
export function grass(g: Ctx, from: number, to: number, push: number, side: number, t: number) {
  for (const [tone, k] of [['#5f7034', 0], ['#8a8a48', 1], ['#74803b', 2]] as const) {
    g.strokeStyle = tone;
    g.lineWidth = 2;
    g.beginPath();
    for (let x = from + k * 3; x < to; x += 9) {
      const r = random(Math.round(x), k + 11);
      const h = 14 + 26 * r;
      const y = 724 - 10 * random(Math.round(x), k + 21);
      const bend = side * push * h * (0.75 + 0.35 * Math.sin(t * 5 + x * 0.02 + r * 2));
      g.moveTo(x, y);
      g.quadraticCurveTo(x + bend * 0.25, y - h * 0.7, x + bend, y - h * (1 - 0.5 * push));
    }
    g.stroke();
  }
}

/** Leaves and dust that fly past; how many and how fast is by the wind. */
export function leaves(g: Ctx, blown: number, speed: number, side: number, from: number, to: number, t: number) {
  const many = Math.round(90 * clamp((speed - 6) / 26));
  const wide = to - from + 80;
  for (let i = 0; i < many; i++) {
    const near = 0.35 + 0.65 * random(i, 31);
    const x = from - 40 + ((((random(i, 32) * wide + blown * near * side) % wide) + wide) % wide);
    const y = 430 + 280 * random(i, 33) * near + 14 * Math.sin(t * (2 + 3 * random(i, 34)) + i);
    g.save();
    g.translate(x, y);
    if (i % 3) {
      g.fillStyle = ['#9c6a34', '#7d5a2c', '#b58a48'][i % 3]!;
      g.rotate(t * (4 + 6 * random(i, 35)));
      g.fillRect(-3.5 * near, -1.8 * near, 7 * near, 3.6 * near);
    } else {
      g.fillStyle = 'rgba(214,196,160,0.38)';
      g.fillRect(-speed * near, 0, speed * 2 * near, 1.5);
    }
    g.restore();
  }
}

/** What the picture needs of the weather at one moment, `t` seconds of the reader's own time. */
export function now(w: Weather, t: number, still: boolean) {
  const s = still ? 0.6 : swell(t);
  const speed = w.mean + (Math.max(w.gust, w.mean) - w.mean) * s;
  const side = across(w.from);
  return { speed, side, push: clamp(kmh(speed) / 125), cloud: burjaness(w.gust, w.from) };
}
