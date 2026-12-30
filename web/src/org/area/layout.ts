// Where the words of the map stand: cards beside their places, and the names of the neighbours in the room
// that is left. Nothing lies over anything else; what finds no room is not written. All in pixels of the map.
export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
export type Point = [number, number];

export const meet = (a: Rect, b: Rect, gap = 0): boolean =>
  a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;
const within = (r: Rect, w: number, h: number, edge: number) => r.x >= edge && r.y >= edge && r.x + r.w <= w - edge && r.y + r.h <= h - edge;

export interface Want {
  key: string;
  /** the place, and how far its mark reaches around it */
  x: number;
  y: number;
  r: number;
  /** the size of its card */
  w: number;
  h: number;
}

/** A place for each card, the first the most important: right or left of its mark, above or below it, else further off,
 * with a line to it. `marks`: those that no card may cover. */
export function spread(wants: Want[], width: number, height: number, marks: Rect[]): Map<string, Rect> {
  const out = new Map<string, Rect>();
  const taken: Rect[] = [];
  for (const { key, x, y, r, w, h } of wants) {
    const own = (m: Rect) => x >= m.x - 1 && x <= m.x + m.w + 1 && y >= m.y - 1 && y <= m.y + m.h + 1;
    const others = marks.filter((m) => !own(m));
    const find = () => {
      for (const far of [0, 0.7, 1.6, 2.6, 3.8, 5].map((k) => r + 5 + k * h)) {
        const spots: Point[] = [
          [x + far, y - h / 2], [x - far - w, y - h / 2], [x - w / 2, y - far - h], [x - w / 2, y + far],
          [x + 0.7 * far, y - 0.7 * far - h], [x + 0.7 * far, y + 0.7 * far], [x - 0.7 * far - w, y - 0.7 * far - h], [x - 0.7 * far - w, y + 0.7 * far],
        ]; // prettier-ignore
        for (const [left, top] of spots) {
          const rect = { x: left, y: top, w, h };
          if (within(rect, width, height, 4) && !taken.some((t) => meet(rect, t, 3)) && !others.some((m) => meet(rect, m))) return rect;
        }
      }
      return null;
    };
    const rect = find();
    if (!rect) continue;
    out.set(key, rect);
    taken.push(rect);
  }
  return out;
}

/** Where a line from the middle of the map to a place outside it leaves the map, `edge` pixels before the frame. */
export function atEdge([x, y]: Point, width: number, height: number, edge: number): { x: number; y: number; angle: number } {
  const [cx, cy] = [width / 2, height / 2];
  const [dx, dy] = [x - cx, y - cy];
  const k = Math.min(1, (cx - edge) / Math.max(1e-6, Math.abs(dx)), (cy - edge) / Math.max(1e-6, Math.abs(dy)));
  return { x: cx + k * dx, y: cy + k * dy, angle: (Math.atan2(-dy, -dx) * 180) / Math.PI };
}

export interface Name {
  text: string;
  x: number;
  y: number;
  size: number;
}

/** Names around their middles, the first the most important; one without room is not written. */
export function placeNames(places: { text: string; x: number; y: number; size: number }[], width: number, height: number, taken: Rect[]): Name[] {
  const full = [...taken];
  return places.flatMap(({ text, x, y, size }) => {
    const [w, h] = [text.length * size * 0.55, size * 1.15];
    const rect = { x: x - w / 2, y: y - h / 2, w, h };
    if (!within(rect, width, height, 2) || full.some((t) => meet(rect, t, 4))) return [];
    full.push(rect);
    return [{ text, x, y, size }];
  });
}
