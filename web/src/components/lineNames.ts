/** Where the name of a line stands: its right end, and the top of the text, in the pixels of the canvas. */
export interface NameAt {
  right: number;
  top: number;
}

/** The names of the horizontal lines of a chart, each by its own line at the right edge: above it, and where another line
 *  or name is in the way, below it. If both are taken, it moves to the left of the names there, so that two lines that lie
 *  close together can both be read. `y`: of each line, downwards; `width`: of its name; `high`: of the text; `off`: between
 *  a line and its name. A name that finds no room stands above its line at the right, as if it were alone. */
export function placeNames(
  lines: { y: number; width: number }[],
  area: { left: number; right: number; bottom: number },
  high: number,
  off: number,
): NameAt[] {
  const placed: (NameAt & { width: number })[] = [];
  const out: NameAt[] = lines.map((l) => ({ right: area.right, top: l.y - off - high }));
  const order = lines.map((_, i) => i).sort((a, b) => lines[a]!.y - lines[b]!.y);
  for (const i of order) {
    const { y, width } = lines[i]!;
    const spots: (NameAt & { crossed: boolean })[] = [];
    for (const top of [y - off - high, y + off]) {
      if (top < 0 || top + high > area.bottom) continue;
      const beside = placed.filter((p) => p.top < top + high && top < p.top + high);
      const crossed = lines.some((l, k) => k !== i && l.y > top && l.y < top + high);
      // at the right edge, or left of any of the names at this height
      for (const right of [area.right, ...beside.map((p) => p.right - p.width - 2 * off)].sort((a, b) => b - a)) {
        if (right - width < area.left) continue;
        if (beside.every((p) => p.right - p.width >= right || right - width >= p.right)) {
          spots.push({ right, top, crossed });
          break;
        }
      }
    }
    // no line through the name comes first, then the right edge
    const best = spots.sort((a, b) => Number(a.crossed) - Number(b.crossed) || b.right - a.right)[0];
    if (best) out[i] = { right: best.right, top: best.top };
    placed.push({ ...out[i]!, width });
  }
  return out;
}
