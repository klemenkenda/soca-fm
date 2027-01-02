// What the board draws and where: the kinds of live events with their icons, events close to each other put
// together, and a place for every name so that none lies on another. All in map units (the map is 1000 wide).
export type Kind = 'fire' | 'nature' | 'crash' | 'hazmat' | 'rescue' | 'closure' | 'quake' | 'nuclear';
export type Risk = 'flood' | 'landslide' | 'wildfire';

/** The event types the board shows. Left out: help with the ill, false alarms, technical help, roadworks, lightning. */
export const KIND_OF: Record<string, Kind> = {
  intervention_fire: 'fire',
  intervention_natural: 'nature',
  intervention_transport: 'crash',
  reported_accident: 'crash',
  intervention_hazmat: 'hazmat',
  intervention_nuclear_other: 'nuclear',
  intervention_rescue: 'rescue',
  closure: 'closure',
  earthquake: 'quake',
};
/** Weaker earthquakes are hardly felt. */
export const FELT = 2;
export const SHOWN_TYPES = Object.keys(KIND_OF);

/** The kind of an event as the board and the alerts page show it; null when they leave it out. */
export function kindOf(e: { type: string; magnitude?: number | null }): Kind | null {
  const kind = KIND_OF[e.type];
  return !kind || (kind === 'quake' && (e.magnitude ?? 0) < FELT) ? null : kind;
}

const INTERVENTION_FOR = 6 * 3_600_000;

/** Whether an intervention of the 112 is too old for the board, which shows them for six hours; the source does not
 * say when one ends. Other events are not judged by this. */
export function isPastIntervention(e: { type: string; t_start: string }, now: number): boolean {
  return e.type.startsWith('intervention_') && now - Date.parse(e.t_start) >= INTERVENTION_FOR;
}

/** On a grid of 24, drawn as lines. */
export const GLYPHS: Record<Kind | Risk, string> = {
  fire: 'M12 21.5c-4 0-6.8-2.7-6.8-6.4 0-3 1.9-4.9 3.5-6.9C10 6.5 10.8 4.8 10.7 2.5c3.2 1.5 5.1 4.3 5 7.3 1-.5 1.5-1.4 1.6-2.5 1.1 1.7 1.7 4 1.5 7.3-.3 4-3 6.9-6.8 6.900Z',
  nature: 'M4.5 14.500a4 4 0 0 1 .3-7.900A6 6 0 0 1 16.5 6a4.3 4.3 0 0 1 2.5 8.200M13 10.5 9.5 16h4L11 21.5',
  crash:
    'M4.5 16.500H3v-4L5 7h11l2.5 5.5 2.5 1v3h-2.500M8.5 16.500h6M4.5 16.500a2 2 0 1 0 4 0 2 2 0 0 0-4 0ZM14.5 16.500a2 2 0 1 0 4 0 2 2 0 0 0-4 0ZM4 12h14',
  hazmat: 'M9.5 3h5M10.5 3v6L4.8 18.500A1.7 1.7 0 0 0 6.3 21h11.400a1.7 1.7 0 0 0 1.5-2.500L13.5 9V3M7.5 15h9',
  rescue:
    'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0ZM8.5 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 0 0-7 0ZM5.6 5.600l4 4M14.4 14.400l4 4M18.4 5.600l-4 4M9.6 14.400l-4 4',
  closure: 'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0ZM7.5 12h9',
  nuclear: 'M12 3.5v11M12 20v.2',
  quake: 'M1.5 12h4l2-6 3.5 13 3-15 3 11 1.5-3h4',
  flood: 'M1.5 15c3.5-3.5 7 3.5 10.5 0s7 3.5 10.5 0M1.5 20c3.5-3.5 7 3.5 10.5 0s7 3.5 10.5 0M6 11V7l6-4.500L18 7v4',
  landslide: 'M2 21 9 5l4 4 9 12ZM14 5.500h.1M18 9h.1M17.5 4.500h.1',
  wildfire:
    'M7.5 21.500v-5M7.5 2.5 3 10h2.500L2.5 16.500h10L9.5 10H12ZM17.5 21.500c-2.2 0-3.5-1.4-3.5-3.3 0-2 1.7-3 2.5-5.2 2.6 1.3 4.5 3 4.5 5.2 0 1.9-1.4 3.3-3.5 3.300Z',
};

export interface Point {
  x: number;
  y: number;
}

/** Events of a kind within `reach` of each other are one mark with all their ids; the first gives the place. It is
 * new when one of them is. */
export function together<T extends Point & { id: number; kind: Kind; fresh: boolean }>(
  events: T[],
  reach = 24,
): (T & { ids: number[] })[] {
  const out: (T & { ids: number[] })[] = [];
  for (const e of events) {
    const near = out.find((o) => o.kind === e.kind && Math.hypot(o.x - e.x, o.y - e.y) < reach);
    if (near) {
      near.ids.push(e.id);
      near.fresh ||= e.fresh;
    } else out.push({ ...e, ids: [e.id] });
  }
  return out;
}

export interface Mark extends Point {
  id: string;
  /** the lines of its name */
  lines: string[];
  /** half the size of the icon */
  r: number;
  /** `calm`: placed by `giveWay`, after all others. A warning of ARSO always keeps its name, and one of ours unless dozens stand side by side; an event may lose it; a
   * standing risk gives way altogether */
  rank: 'official' | 'alert' | 'event' | 'risk' | 'calm';
  /** the size of its name against the others' */
  type?: number;
  /** an alarm or radiation: keeps its name whatever lies there */
  must?: boolean;
}
type Side = 'right' | 'left' | 'below' | 'above';
export interface Placed extends Mark {
  side: Side | null;
  /** only the first line has room */
  short?: boolean;
}

type Box = [number, number, number, number];
const CHAR = 7;
const LINE = 14;
const GAP = 4;
const hit = (a: Box, b: Box) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
const iconBox = (m: Mark): Box => [m.x - m.r, m.y - m.r, m.x + m.r, m.y + m.r];

function nameBox(m: Mark, side: Side): Box {
  const w = Math.max(...m.lines.map((l) => l.length)) * CHAR * (m.type ?? 1);
  const h = m.lines.length * LINE * (m.type ?? 1);
  if (side === 'right') return [m.x + m.r + GAP, m.y - h / 2, m.x + m.r + GAP + w, m.y + h / 2];
  if (side === 'left') return [m.x - m.r - GAP - w, m.y - h / 2, m.x - m.r - GAP, m.y + h / 2];
  if (side === 'below') return [m.x - w / 2, m.y + m.r + GAP, m.x + w / 2, m.y + m.r + GAP + h];
  return [m.x - w / 2, m.y - m.r - GAP - h, m.x + w / 2, m.y - m.r - GAP];
}

const SIDES = ['right', 'left', 'below', 'above'] as const;
/** A mark as it is where there is no room for more than its name. */
const nameOnly = <T extends Mark>(m: T): T => ({ ...m, lines: m.lines.slice(0, 1) });
const shared = (a: Box, b: Box) => Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
/** The side for a name that has to lie somewhere: within the map, or where the edge cuts off least; of those where it covers least of `from`. */
function leastBad(m: Mark, from: Box[], width: number, height: number): Side {
  const tries = SIDES.map((side) => {
    const b = nameBox(m, side);
    const cut = (b[2] - b[0]) * (b[3] - b[1]) - shared(b, [0, 0, width, height]);
    return { side, cut: Math.round(cut), covers: from.reduce((sum, o) => sum + shared(b, o), 0) };
  });
  return tries.sort((a, b) => a.cut - b.cut || a.covers - b.covers)[0]!.side;
}

/** Gives every mark a side for its name, the important ones (first in the list) before the others. */
export function place(marks: Mark[], width: number, height: number): Placed[] {
  // names keep off every live icon, also of those that come later
  const taken: Box[] = marks.filter((m) => m.rank !== 'risk').map(iconBox);
  // a warning lies on top of the events, so where there is no room it may cover them, but no other warning
  const warnings: Box[] = marks.filter((m) => m.rank === 'alert' || m.rank === 'official').map(iconBox);
  const out: Placed[] = [];
  for (const m of marks) {
    const risk = m.rank === 'risk';
    if (risk && taken.some((b) => hit(b, iconBox(m)))) continue;
    const fits = (of: Mark, s: Side, from: Box[]) => {
      const b = nameBox(of, s);
      return b[0] >= 0 && b[1] >= 0 && b[2] <= width && b[3] <= height && !from.some((o) => hit(o, b));
    };
    const side = SIDES.find((s) => fits(m, s, taken));
    if (risk && !side) continue;
    if (risk) taken.push(iconBox(m));
    if ((m.rank === 'alert' || m.rank === 'official') && !side) {
      const first = nameOnly(m);
      // over no other warning, and over as little of the events as may be: rather the name alone than an icon covered
      const tries = [m, first].flatMap((of) => SIDES.filter((s) => fits(of, s, warnings)).map((s) => ({ of, s, covers: taken.reduce((sum, b) => sum + shared(nameBox(of, s), b), 0) })));
      const over = tries.sort((a, b) => a.covers - b.covers)[0];
      const short = over?.of !== m;
      const chosen = over?.s ?? (m.must || m.rank === 'official' ? leastBad(first, warnings, width, height) : null);
      if (chosen) {
        const name = nameBox(short ? first : m, chosen);
        taken.push(name);
        warnings.push(name);
      }
      out.push({ ...m, side: chosen, short });
      continue;
    }
    if (side) taken.push(nameBox(m, side));
    if (side && (m.rank === 'alert' || m.rank === 'official')) warnings.push(nameBox(m, side));
    out.push({ ...m, side: side ?? null });
  }
  return out;
}

/** A small mark that gives way to all others: beside their icons and names where there is room within `reach`, else
 * at its place, below them. Never the other way round: thirty planned power cuts must not push the name of a fire away. */
export function giveWay(marks: Mark[], placed: Placed[], width: number, height: number, reach = 20): Placed[] {
  const taken = placed.flatMap((m) => (m.side ? [iconBox(m), nameBox(m.short ? nameOnly(m) : m, m.side)] : [iconBox(m)]));
  return marks.map((m) => {
    const free = (p: Point) => {
      const b = iconBox({ ...m, ...p });
      return b[0] >= 0 && b[1] >= 0 && b[2] <= width && b[3] <= height && !taken.some((o) => hit(o, b));
    };
    const tries = [0, reach / 2, reach].flatMap((d) =>
      Array.from({ length: d ? 12 : 1 }, (_, i) => ({ x: m.x + d * Math.cos((i * Math.PI) / 6), y: m.y + d * Math.sin((i * Math.PI) / 6) })),
    );
    const at = tries.find(free) ?? m;
    taken.push(iconBox({ ...m, x: at.x, y: at.y }));
    return { ...m, x: at.x, y: at.y, side: null };
  });
}

type Geometry = { [key: string]: unknown } | null | undefined;
const outer = (g: Geometry): number[][][] =>
  g?.type === 'Polygon'
    ? [(g.coordinates as number[][][])[0]!]
    : g?.type === 'MultiPolygon'
      ? (g.coordinates as number[][][][]).map((p) => p[0]!)
      : [];

/** Whether a place lies in an area (its outer rings). */
export function within(lon: number, lat: number, geometry: Geometry): boolean {
  return outer(geometry).some((ring) => {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i] as [number, number];
      const [xj, yj] = ring[j] as [number, number];
      if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  });
}

/** The centre of gravity of an area's largest ring, in degrees. */
export function centreOf(geometry: Geometry): [number, number] | null {
  let best: [number, number, number] | null = null;
  for (const ring of outer(geometry)) {
    let a = 0;
    let x = 0;
    let y = 0;
    const [ox, oy] = ring[0] as [number, number]; // from its first point, or the small differences are lost
    for (let i = 0; i < ring.length - 1; i++) {
      const [x1, y1] = [ring[i]![0]! - ox, ring[i]![1]! - oy];
      const [x2, y2] = [ring[i + 1]![0]! - ox, ring[i + 1]![1]! - oy];
      const c = x1 * y2 - x2 * y1;
      a += c;
      x += (x1 + x2) * c;
      y += (y1 + y2) * c;
    }
    if (a !== 0 && (!best || Math.abs(a) > best[2])) best = [ox + x / (3 * a), oy + y / (3 * a), Math.abs(a)];
  }
  return best && [best[0], best[1]];
}
