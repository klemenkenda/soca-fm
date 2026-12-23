// The line of time of the sources: how it is cut into pieces, and where each mark stands. Nothing here knows a fixed
// scale: the pieces follow from the span shown, the width and how many came, for five days as for five years.
import { ZONE } from '../../format';

export const MIN = 60_000;
export const HOUR = 60 * MIN;
export const DAY = 24 * HOUR;
export type Unit = '10min' | 'hour' | '3h' | '6h' | '12h' | 'day' | 'week' | 'month' | 'quarter' | 'year';
/** How long a piece is about, for choosing; its true ends come from the calendar. */
export const LONG: Record<Unit, number> = {
  '10min': 10 * MIN, hour: HOUR, '3h': 3 * HOUR, '6h': 6 * HOUR, '12h': 12 * HOUR,
  day: DAY, week: 7 * DAY, month: 30.4 * DAY, quarter: 91.3 * DAY, year: 365.25 * DAY,
}; // prettier-ignore
const UNITS = Object.keys(LONG) as Unit[];

const parts = new Intl.DateTimeFormat('en-GB', {
  timeZone: ZONE, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric',
}); // prettier-ignore
/** The clock on the wall in Slovenia, as if it were UTC: its UTC fields are the local ones. */
export function wall(t: number): number {
  const p = Object.fromEntries(parts.formatToParts(t).map((x) => [x.type, Number(x.value)]));
  return Date.UTC(p.year!, p.month! - 1, p.day, p.hour, p.minute, p.second) + (((t % 1000) + 1000) % 1000);
}
/** The instant at which the clock shows this. */
export function instant(w: number): number {
  const guess = w - (wall(w) - w);
  return w - (wall(guess) - guess);
}

/** The beginning of the piece that holds `w`, on the wall's clock; weeks begin on Monday. */
function floor(w: number, unit: Unit): number {
  const d = new Date(w);
  const [y, m, day] = [d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()];
  if (unit === 'year') return Date.UTC(y, 0);
  if (unit === 'quarter') return Date.UTC(y, m - (m % 3));
  if (unit === 'month') return Date.UTC(y, m);
  if (unit === 'week') return Date.UTC(y, m, day - ((d.getUTCDay() + 6) % 7));
  return Math.floor(w / LONG[unit]) * LONG[unit];
}
function after(w: number, unit: Unit): number {
  const d = new Date(w);
  if (unit === 'year') return Date.UTC(d.getUTCFullYear() + 1, 0);
  if (unit === 'quarter') return Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 3);
  if (unit === 'month') return Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1);
  return w + LONG[unit];
}
export interface Piece {
  from: number;
  to: number;
}
/** The pieces that touch a span, in instants. */
export function pieces(from: number, to: number, unit: Unit): Piece[] {
  const out: Piece[] = [];
  for (let w = floor(wall(from), unit); ; ) {
    const next = after(w, unit);
    const piece = { from: instant(w), to: instant(next) };
    if (piece.from >= to) return out;
    if (piece.to > from) out.push(piece);
    w = next;
  }
}
/** The finest unit whose pieces are at least `least` points wide. */
export function unitFor(span: number, width: number, least: number, among: readonly Unit[] = UNITS): Unit {
  return among.find((u) => (LONG[u] / span) * width >= least) ?? among[among.length - 1]!;
}

export interface Placed<T> extends Piece {
  /** Left edge and width in points. */
  x: number;
  wide: number;
  items: T[];
  /** Too many to stand apart: one mark with a number. */
  joined: boolean;
}
export const PITCH = 27; // from one mark to the next
/** The sources of a span in piles, one pile a piece of time. The finest pieces in which everybody finds a place are
 * taken; if there are none, marks of the full piles are joined into one with their number. */
export function piles<T extends { at: number }>(items: T[], from: number, to: number, width: number, rows: number): { unit: Unit; piles: Placed<T>[] } {
  const scale = width / (to - from);
  const inside = items.filter((i) => i.at >= from && i.at < to).sort((a, b) => a.at - b.at);
  const made = (unit: Unit): Placed<T>[] =>
    pieces(from, to, unit)
      .map((p) => {
        const own = inside.filter((i) => i.at >= p.from && i.at < p.to);
        const x = Math.max(0, (p.from - from) * scale);
        const wide = Math.min(width, (p.to - from) * scale) - x;
        return { ...p, x, wide, items: own, joined: own.length > Math.max(1, Math.floor(wide / PITCH)) * rows };
      })
      .filter((p) => p.items.length > 0);
  const wideEnough = UNITS.filter((u) => LONG[u] * scale >= PITCH);
  for (const unit of wideEnough) {
    if (LONG[unit] * scale > width / 2 && unit !== wideEnough[0]) break; // a pile of half the picture says nothing of time
    const found = made(unit);
    if (!found.some((p) => p.joined)) return { unit, piles: found };
  }
  const unit = unitFor(to - from, width, 2 * PITCH);
  return { unit, piles: made(unit) };
}

/** What the pace of the whole story asks for: how long a source is new, and what the busiest piece is counted in. */
export function pace(span: number): { fresh: number; unit: 'day' | 'week' | 'month' } {
  if (span <= 60 * DAY) return { fresh: DAY, unit: 'day' };
  if (span <= 400 * DAY) return { fresh: 7 * DAY, unit: 'week' };
  return { fresh: 30 * DAY, unit: 'month' };
}
/** The piece in which the most came, the newer of two alike. */
export function busiest(times: number[], unit: Unit): (Piece & { n: number }) | null {
  const counts = new Map<number, number>();
  for (const t of times) {
    const w = floor(wall(t), unit);
    counts.set(w, (counts.get(w) ?? 0) + 1);
  }
  const best = [...counts].sort((a, b) => b[1] - a[1] || b[0] - a[0])[0];
  return best ? { from: instant(best[0]), to: instant(after(best[0], unit)), n: best[1] } : null;
}

export const STEPS = { year: 365 * DAY, month: 31 * DAY, week: 7 * DAY, day: DAY, hours: 6 * HOUR } as const;
export type Step = keyof typeof STEPS;
/** The steps of the zoom that make sense for the span there is. */
export const steps = (span: number): Step[] => (Object.keys(STEPS) as Step[]).filter((s) => STEPS[s] < 0.7 * span);

/** A span moved so that it lies within the whole, and no longer than it. */
export function within(from: number, to: number, whole: Piece): Piece {
  const long = Math.min(Math.max(to - from, 30 * MIN), whole.to - whole.from);
  const start = Math.min(Math.max(from, whole.from), whole.to - long);
  return { from: start, to: start + long };
}
