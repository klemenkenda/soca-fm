// The dark map: the country, its grid of high voltage, the plants, and light over the borders. Points are those of
// components/overview/geo, 1000 wide.
import type { MapBase } from '../../api/queries';
import type { Schemas } from '../../api/client';
import { HEIGHT, pathOf, project, WIDTH } from '../../components/overview/geo';
import type { Country } from './data';

type Grid = Schemas['MapGrid'];
type Ctx = CanvasRenderingContext2D;
type Point = [number, number];

/** Where the arrow of a border stands: from inside the country to outside. It stands for the whole border. */
export const GATES: Record<Country, { from: Point; to: Point }> = {
  AT: { from: project(14.72, 46.36), to: project(14.72, 46.76) },
  HU: { from: project(16.16, 46.6), to: project(16.62, 46.74) },
  HR: { from: project(15.12, 45.7), to: project(15.42, 45.44) },
  IT: { from: project(13.98, 45.84), to: project(13.46, 45.78) },
};
const VOLT: Record<number, { width: number; colour: string; glow: number }> = {
  110: { width: 1.1, colour: 'rgba(224,160,82,0.42)', glow: 0 },
  220: { width: 1.9, colour: 'rgba(247,186,98,0.72)', glow: 7 },
  400: { width: 2.8, colour: 'rgba(255,229,178,0.92)', glow: 13 },
};
const FLOW = '#7fe3ff';

/** What does not move: it is painted once for each size. `quiet`: the grid steps back behind measured lines. */
export function ground(g: Ctx, base: MapBase | undefined, grid: Grid | undefined, quiet: boolean) {
  const sky = g.createRadialGradient(WIDTH * 0.5, HEIGHT * 0.45, 60, WIDTH * 0.5, HEIGHT * 0.5, 720);
  sky.addColorStop(0, '#10263a');
  sky.addColorStop(1, '#060d16');
  g.fillStyle = sky;
  g.fillRect(-400, -400, WIDTH + 800, HEIGHT + 800);
  if (base?.country) {
    const land = new Path2D(pathOf(base.country));
    g.save();
    g.shadowColor = 'rgba(90,170,220,0.55)';
    g.shadowBlur = 26;
    g.fillStyle = '#14304a';
    g.fill(land);
    g.restore();
    g.strokeStyle = 'rgba(150,205,240,0.55)';
    g.lineWidth = 1.2;
    g.stroke(land);
    g.strokeStyle = 'rgba(80,150,210,0.28)';
    g.lineWidth = 1;
    for (const r of base.rivers) g.stroke(new Path2D(pathOf(r.geometry)));
  }
  g.lineCap = g.lineJoin = 'round';
  g.globalAlpha = quiet ? 0.45 : 1;
  for (const line of grid?.lines ?? []) {
    const v = VOLT[line.voltage_kv ?? 110] ?? VOLT[110]!;
    g.strokeStyle = v.colour;
    g.lineWidth = v.width;
    g.shadowColor = '#ffb347';
    g.shadowBlur = quiet ? 0 : v.glow;
    g.stroke(new Path2D(pathOf(line.geometry)));
  }
  g.shadowBlur = 0;
  g.fillStyle = 'rgba(255,225,170,0.75)';
  for (const s of grid?.substations ?? []) {
    const [x, y] = project(s.lon, s.lat);
    g.fillRect(x - 1.3, y - 1.3, 2.6, 2.6);
  }
  g.globalAlpha = 1;
}

/** The radius of a plant: its area goes with the power. */
export const radiusOf = (mw: number) => 1.15 * Math.sqrt(Math.max(0, mw));

export interface PlantNow {
  x: number;
  y: number;
  kind: string;
  colour: string;
  /** Its greatest power, MW, where known. */
  most: number | null;
  /** What it gives now; undefined: nobody measures it for us; null: no value at this time. */
  now: number | null | undefined;
}
/** A disc for what a plant gives now within a ring for the most it can give. It breathes while it runs. */
export function plant(g: Ctx, p: PlantNow, t: number, still: boolean) {
  const ring = radiusOf(p.most ?? Math.max(12, Math.abs(p.now ?? 0)));
  if (p.now === undefined) {
    g.strokeStyle = 'rgba(170,200,222,0.75)';
    g.lineWidth = 1.2;
    g.setLineDash([2.5, 2.5]);
    g.beginPath();
    g.arc(p.x, p.y, Math.max(4, ring), 0, Math.PI * 2);
    g.stroke();
    g.setLineDash([]);
    return;
  }
  g.fillStyle = 'rgba(8,18,30,0.62)';
  g.strokeStyle = p.now === null ? 'rgba(170,200,222,0.6)' : p.colour;
  g.lineWidth = 2;
  g.beginPath();
  g.arc(p.x, p.y, ring, 0, Math.PI * 2);
  g.fill();
  g.stroke();
  if (!p.now) return;
  const share = Math.min(1, Math.abs(p.now) / (p.most ?? Math.abs(p.now)));
  const breath = still ? 0.5 : 0.5 + 0.5 * Math.sin(t * (1.1 + 1.6 * share) + p.x);
  const r = radiusOf(Math.abs(p.now));
  const halo = g.createRadialGradient(p.x, p.y, r * 0.4, p.x, p.y, r * (1.7 + 0.5 * breath) + 5);
  halo.addColorStop(0, p.colour);
  halo.addColorStop(1, 'rgba(0,0,0,0)');
  g.globalAlpha = 0.45 + 0.35 * breath;
  g.fillStyle = halo;
  g.beginPath();
  g.arc(p.x, p.y, r * (1.7 + 0.5 * breath) + 5, 0, Math.PI * 2);
  g.fill();
  g.globalAlpha = 1;
  g.fillStyle = p.colour;
  g.beginPath();
  g.arc(p.x, p.y, r, 0, Math.PI * 2);
  if (p.now > 0) g.fill();
  else {
    // it takes power: a ring that is not filled
    g.lineWidth = 4;
    g.stroke();
  }
}

/** Light that moves from one point to another; wider and faster with more power. `run` is how far it has come. */
export function stream(g: Ctx, from: Point, to: Point, mw: number, run: number, wide = 1) {
  const [a, b] = mw >= 0 ? [from, to] : [to, from];
  const size = Math.abs(mw);
  if (size < 1) return;
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]];
  const long = Math.hypot(dx, dy);
  const w = wide * (5 + 20 * Math.sqrt(Math.min(1, size / 1500)));
  g.save();
  g.translate(a[0], a[1]);
  g.rotate(Math.atan2(dy, dx));
  const bed = g.createLinearGradient(0, 0, long, 0);
  bed.addColorStop(0, 'rgba(110,215,255,0)');
  bed.addColorStop(0.35, 'rgba(110,215,255,0.24)');
  bed.addColorStop(1, 'rgba(110,215,255,0.34)');
  g.fillStyle = bed;
  g.beginPath();
  g.moveTo(0, -w / 2);
  g.lineTo(long - w * 0.6, -w / 2);
  g.lineTo(long - w * 0.6, -w * 0.95);
  g.lineTo(long + w * 0.5, 0);
  g.lineTo(long - w * 0.6, w * 0.95);
  g.lineTo(long - w * 0.6, w / 2);
  g.lineTo(0, w / 2);
  g.fill();
  g.strokeStyle = FLOW;
  g.lineWidth = Math.max(1.6, w * 0.2);
  g.lineCap = g.lineJoin = 'round';
  g.shadowColor = FLOW;
  g.shadowBlur = 9;
  const gap = Math.max(16, w * 0.95);
  for (let x = (((run % gap) + gap) % gap) - gap; x < long; x += gap) {
    if (x < 0) continue;
    g.globalAlpha = Math.min(1, (x / long) * 2.2) * Math.min(1, (long - x) / 10 + 0.35);
    g.beginPath();
    g.moveTo(x - w * 0.22, -w * 0.34);
    g.lineTo(x + w * 0.12, 0);
    g.lineTo(x - w * 0.22, w * 0.34);
    g.stroke();
  }
  g.restore();
}
/** How far the light goes in a second. */
export const pace = (mw: number) => 14 + 62 * Math.min(1, Math.abs(mw) / 1200);

/** The end of a line at the border of a country, and a point some way back on the same piece. */
export function crossing(geometry: { [key: string]: unknown }, country: string): { from: Point; to: Point } | null {
  const c = geometry.coordinates as number[][] | number[][][];
  const pieces = (geometry.type === 'LineString' ? [c] : c) as number[][][];
  // Austria lies in the north, Croatia in the south-east
  const far = (p: number[]) => (country === 'AT' ? p[1]! : p[0]! * 0.7 - p[1]!);
  let best: { piece: number[][]; i: number } | null = null;
  for (const piece of pieces) piece.forEach((p, i) => (!best || far(p) > far(best.piece[best.i]!)) && (best = { piece, i }));
  if (!best) return null;
  const { piece, i } = best as { piece: number[][]; i: number };
  const end = project(piece[i]![0]!, piece[i]![1]!);
  // the way of the line is taken over some 24 points of the map, not from its last bend
  const far24 = (p: Point) => Math.abs(Math.hypot(end[0] - p[0], end[1] - p[1]) - 24);
  const others = piece.map((p) => project(p[0]!, p[1]!)).filter((p) => Math.hypot(end[0] - p[0], end[1] - p[1]) >= 1);
  if (others.length === 0) return null;
  const back = others.reduce((a, b) => (far24(b) < far24(a) ? b : a));
  const d = Math.hypot(end[0] - back[0], end[1] - back[1]);
  const [ux, uy] = [(end[0] - back[0]) / d, (end[1] - back[1]) / d];
  return { from: [end[0] - ux * 14, end[1] - uy * 14], to: [end[0] + ux * 56, end[1] + uy * 56] };
}
