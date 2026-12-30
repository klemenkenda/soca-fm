// Vector tiles of our own API drawn on a canvas, as a layer of Leaflet: the entities, the networks
// of roads and rivers, the flood zones. What a tile holds is kept, so that the thing under the
// pointer can be told and a chosen one drawn stronger without asking again.
import { VectorTile } from '@mapbox/vector-tile';
import L from 'leaflet';
import { PbfReader } from 'pbf';

import { corners, type Shape } from './entityKinds';
import { drawGlyph, type Glyph, LARGER } from './glyphs';

const SIZE = 512; // twice the usual side: a quarter of the requests
const DEEPEST = 17; // of the map; the API's tiles end one level sooner, as ours are twice as large

type Pt = { x: number; y: number };
export interface Thing {
  /** 1 point, 2 line, 3 area */
  kind: number;
  /** in pixels of the tile */
  parts: Pt[][];
  props: Record<string, string | number | boolean>;
}
export interface Style {
  colour: string;
  shape: Shape;
  /** of a line or an edge, px */
  width: number;
  dash?: number[];
  /** opacity of an area's inside; 0: the edge alone */
  fill: number;
  /** hardly any inside, also when chosen: something else is drawn there */
  hollow?: boolean;
  /** a point's symbol, drawn in place of the shape */
  glyph?: Glyph;
  /** where the symbol would be too small: a flat oval in place of the dot */
  flat?: boolean;
  /** a point larger than the others */
  scale?: number;
  /** the symbol also from afar, as small as it can be read */
  always?: boolean;
}
export interface TileOptions {
  /** the address of a tile, or null where there is nothing to ask */
  url: (z: number, x: number, y: number) => string | null;
  style: (props: Thing['props'], zoom: number) => Style;
  /** what lies between the points' edge and the ground */
  halo: string;
  chosen?: number | null;
  /** what is in the tile and not drawn, nor found under the pointer */
  hidden?: (props: Thing['props']) => boolean;
  strong?: string;
}

/** The things of a tile's bytes, in pixels of a tile of `SIZE`. */
export function decode(bytes: ArrayBuffer): Thing[] {
  if (bytes.byteLength === 0) return [];
  const out: Thing[] = [];
  for (const layer of Object.values(new VectorTile(new PbfReader(new Uint8Array(bytes))).layers)) {
    const k = SIZE / layer.extent;
    for (let i = 0; i < layer.length; i++) {
      const f = layer.feature(i);
      out.push({
        kind: f.type,
        parts: f.loadGeometry().map((ring) => ring.map((p) => ({ x: p.x * k, y: p.y * k }))),
        props: f.properties,
      });
    }
  }
  return out;
}

export const radiusAt = (zoom: number) => (zoom < 9 ? 3.4 : zoom < 11 ? 4.6 : zoom < 14 ? 6 : 7.5);

function toLine(p: Pt, a: Pt, b: Pt): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const d = dx * dx + dy * dy;
  const t = d === 0 ? 0 : Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / d));
  return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
}
function inside(p: Pt, rings: Pt[][]): boolean {
  let is = false;
  for (const ring of rings)
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const a = ring[i]!;
      const b = ring[j]!;
      if (a.y > p.y !== b.y > p.y && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) is = !is;
    }
  return is;
}
const areaOf = (rings: Pt[][]) =>
  Math.abs(
    rings.reduce((sum, r) => sum + r.reduce((s, a, i) => s + a.x * r[(i + 1) % r.length]!.y - r[(i + 1) % r.length]!.x * a.y, 0), 0),
  );

/** The thing at a place of a tile: the nearest point, else the nearest line, else the smallest area. */
export function thingAt(things: Thing[], p: Pt, reach: number): Thing | null {
  let best: Thing | null = null;
  let rank = Infinity;
  for (const t of things) {
    let r = Infinity;
    if (t.kind === 1) {
      const d = Math.min(...t.parts.flat().map((q) => Math.hypot(q.x - p.x, q.y - p.y)));
      if (d <= reach + 2) r = d;
    } else if (t.kind === 2) {
      let d = Infinity;
      for (const line of t.parts) for (let i = 1; i < line.length; i++) d = Math.min(d, toLine(p, line[i - 1]!, line[i]!));
      if (d <= 5) r = 1e3 + d;
    } else if (inside(p, t.parts)) r = 1e6 + areaOf(t.parts);
    if (r < rank) {
      rank = r;
      best = t;
    }
  }
  return best;
}

/** The least half size at which a symbol can be read, in pixels. */
const READABLE = 6.5;

function draw(ctx: CanvasRenderingContext2D, things: Thing[], zoom: number, o: TileOptions) {
  const trace = (parts: Pt[][], close: boolean) => {
    ctx.beginPath();
    for (const part of parts) {
      part.forEach((p, i) => (i === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
      if (close) ctx.closePath();
    }
  };
  const isChosen = (t: Thing) => o.chosen != null && t.props.id === o.chosen;
  // areas under lines under points; of the points the common types under the rare, so that one power plant
  // is not lost among fire stations; the chosen one last of its kind
  const many = new Map<unknown, number>();
  const sort = (t: Thing) => `${String(t.props.type)}/${String(t.props.plant ?? '')}`;
  for (const t of things) many.set(sort(t), (many.get(sort(t)) ?? 0) + 1);
  const rare = (t: Thing) => (t.kind === 1 ? -many.get(sort(t))! : 0);
  const order = [...things].sort((a, b) => b.kind - a.kind || Number(isChosen(a)) - Number(isChosen(b)) || rare(a) - rare(b));
  ctx.lineJoin = 'round';
  for (const t of order) {
    const s = o.style(t.props, zoom);
    const chosen = isChosen(t);
    ctx.setLineDash(chosen && !s.hollow ? [] : (s.dash ?? []));
    if (t.kind === 1) {
      ctx.setLineDash([]);
      const plain = radiusAt(zoom) * (s.scale ?? 1) * (chosen ? 1.7 : 1);
      const r = s.glyph && s.always ? Math.max(plain, READABLE / LARGER) : plain;
      if (s.glyph && (chosen || s.always || r * LARGER >= READABLE)) {
        const edge = chosen ? (o.strong ?? s.colour) : o.halo;
        for (const p of t.parts.flat()) {
          // the chosen one: a dark edge around the pale one, so that the shape stays clear
          if (chosen) drawGlyph(ctx, s.glyph, p.x, p.y, r * LARGER, { colour: s.colour, edge, edgeWidth: 4 });
          drawGlyph(ctx, s.glyph, p.x, p.y, r * LARGER, { colour: s.colour, edge: o.halo, edgeWidth: 1.6 });
        }
        continue;
      }
      for (const p of t.parts.flat()) {
        const shape = s.glyph ? null : corners(s.shape, p.x, p.y, r); // too small for its symbol: a dot
        if (shape) trace([shape.map(([x, y]) => ({ x, y }))], true);
        else {
          ctx.beginPath();
          ctx.ellipse(p.x, p.y, s.flat ? r * 1.45 : r, s.flat ? r * 0.8 : r, 0, 0, 2 * Math.PI);
        }
        const ring = !s.glyph && s.shape === 'ring';
        ctx.fillStyle = ring ? o.halo : s.colour;
        ctx.fill();
        ctx.strokeStyle = chosen ? (o.strong ?? s.colour) : ring ? s.colour : o.halo;
        ctx.lineWidth = chosen ? 2.5 : ring ? 2 : 1;
        ctx.stroke();
      }
      continue;
    }
    trace(t.parts, t.kind === 3);
    if (t.kind === 3 && (s.fill > 0 || chosen)) {
      ctx.globalAlpha = chosen && !s.hollow ? Math.max(0.3, s.fill) : s.fill;
      ctx.fillStyle = s.colour;
      ctx.fill('evenodd');
      ctx.globalAlpha = 1;
    }
    if (chosen && t.kind === 2) {
      ctx.strokeStyle = o.strong ?? s.colour;
      ctx.lineWidth = s.width + 5;
      ctx.stroke();
    }
    ctx.strokeStyle = chosen && t.kind === 3 ? (o.strong ?? s.colour) : s.colour;
    ctx.lineWidth = s.width + (chosen ? 1.5 : 0);
    if (ctx.lineWidth > 0 && s.width > 0) ctx.stroke();
  }
}

/** Waits when the server says that there were too many requests, a few times. */
async function ask(url: string, signal: AbortSignal): Promise<ArrayBuffer> {
  for (let turn = 0; ; turn++) {
    const answer = await fetch(url, { signal });
    if (answer.ok) return answer.arrayBuffer();
    if (answer.status !== 429 || turn === 3) throw new Error(`HTTP ${answer.status}`);
    const wait = Number(answer.headers.get('Retry-After')) || 2;
    await new Promise((done) => setTimeout(done, Math.min(wait, 20) * 1000));
    signal.throwIfAborted();
  }
}

type Held = { canvas: HTMLCanvasElement; zoom: number; all: Thing[]; things: Thing[]; stop: AbortController };

/** Of a tile's address: only what lies in this municipality, cut at its border. */
export const withinOf = (municipality: number | undefined): string => (municipality == null ? '' : `&municipality=${municipality}`);

export class VectorTiles extends L.GridLayer {
  private held = new Map<string, Held>();
  private o: TileOptions;

  constructor(o: TileOptions, options: L.GridLayerOptions = {}) {
    super({ tileSize: SIZE, maxNativeZoom: DEEPEST, updateWhenZooming: false, keepBuffer: 1, ...options });
    this.o = o;
    this.on('tileunload', (e) => {
      const key = this.keyOf((e as L.TileEvent).coords);
      this.held.get(key)?.stop.abort();
      this.held.delete(key);
    });
  }

  private keyOf(c: L.Coords) {
    return `${c.z}/${c.x}/${c.y}`;
  }

  protected override createTile(coords: L.Coords, done: L.DoneCallback): HTMLElement {
    const canvas = document.createElement('canvas');
    const sharp = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = canvas.height = SIZE * sharp;
    const held: Held = { canvas, zoom: coords.z, all: [], things: [], stop: new AbortController() };
    this.held.set(this.keyOf(coords), held);
    const url = this.o.url(coords.z - 1, coords.x, coords.y);
    if (url == null) {
      setTimeout(() => done(undefined, canvas));
      return canvas;
    }
    ask(url, held.stop.signal)
      .then((bytes) => {
        held.all = decode(bytes);
        held.things = this.seen(held.all);
        this.paint(held);
        done(undefined, canvas);
      })
      .catch((e: unknown) => {
        if (held.stop.signal.aborted) return;
        done(e instanceof Error ? e : new Error(String(e)), canvas);
      });
    return canvas;
  }

  private paint({ canvas, zoom, things }: Held) {
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const sharp = canvas.width / SIZE;
    ctx.setTransform(sharp, 0, 0, sharp, 0, 0);
    ctx.clearRect(0, 0, SIZE, SIZE);
    draw(ctx, things, zoom, this.o);
  }

  /** Draws one thing stronger than the others; nothing is asked again. */
  choose(id: number | null) {
    if (this.o.chosen === id) return;
    this.o.chosen = id;
    for (const h of this.held.values()) this.paint(h);
  }

  private seen(all: Thing[]) {
    const { hidden } = this.o;
    return hidden ? all.filter((t) => !hidden(t.props)) : all;
  }

  /** Draws some things no more, or again; nothing is asked again. */
  hide(hidden: TileOptions['hidden']) {
    this.o.hidden = hidden;
    for (const h of this.held.values()) {
      h.things = this.seen(h.all);
      this.paint(h);
    }
  }

  /** Asks for nothing more; what is drawn stays. */
  halt() {
    for (const h of this.held.values()) h.stop.abort();
  }

  /** What is drawn at a place. */
  at(map: L.Map, where: L.LatLng): Thing | null {
    const z = Math.min(Math.round(map.getZoom()), DEEPEST);
    const p = map.project(where, z);
    const x = Math.floor(p.x / SIZE);
    const y = Math.floor(p.y / SIZE);
    const held = this.held.get(`${z}/${x}/${y}`);
    return held ? thingAt(held.things, { x: p.x - x * SIZE, y: p.y - y * SIZE }, radiusAt(z) * LARGER) : null;
  }
}
