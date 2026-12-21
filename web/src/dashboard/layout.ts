// Where widgets stand: a grid of 12 columns. A widget that is moved or resized pushes away what it
// comes to lie on, and everything then rises as far as it can, so there are no holes and no overlaps.
import type { DashboardSpec } from '../api/queries';

export const COLUMNS = 12;
export type Place = DashboardSpec['layout'][number];

const meet = (a: Place, b: Place) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const between = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const reading = (a: Place, b: Place) => a.y - b.y || a.x - b.x;

/** The layout with `moved` where it was put, the others out of its way in the order they were in. */
export function settle(layout: Place[], moved?: string): Place[] {
  const placed: Place[] = [];
  const queue = [...layout.filter((p) => p.id === moved), ...layout.filter((p) => p.id !== moved).sort(reading)];
  for (const p of queue) {
    const next = { ...p };
    while (placed.some((q) => meet(q, next))) next.y += 1;
    placed.push(next);
  }
  const risen: Place[] = [];
  for (const p of placed.sort(reading)) {
    const next = { ...p };
    const up = () => ({ ...next, y: next.y - 1 });
    while (next.y > 0 && !risen.some((q) => meet(q, up()))) next.y -= 1;
    risen.push(next);
  }
  return risen.sort(reading);
}

export function moveTo(layout: Place[], id: string, x: number, y: number): Place[] {
  const put = (p: Place) => ({ ...p, x: between(x, 0, COLUMNS - p.w), y: Math.max(0, y) });
  return settle(
    layout.map((p) => (p.id === id ? put(p) : p)),
    id,
  );
}

export function resizeTo(layout: Place[], id: string, w: number, h: number): Place[] {
  const put = (p: Place) => ({ ...p, w: between(w, Math.min(2, COLUMNS - p.x), COLUMNS - p.x), h: between(h, 1, 30) });
  return settle(
    layout.map((p) => (p.id === id ? put(p) : p)),
    id,
  );
}

/** A new widget in the first gap it fits in, else below the others. */
export function append(layout: Place[], id: string, w: number, h: number): Place[] {
  for (let y = 0; ; y += 1)
    for (let x = 0; x + w <= COLUMNS; x += 1) {
      const next = { id, x, y, w, h };
      if (!layout.some((p) => meet(p, next))) return settle([...layout, next]);
    }
}
