// A tree of branches that the wind can bend, grown once from a number so that it is the same at every visit.
export interface Branch {
  parent: number;
  length: number;
  /** Radians from the parent; the trunk's from straight up. */
  turn: number;
  width: number;
  /** How far up the tree: thin branches give way more. */
  level: number;
}

export function grow(seed: number, height: number, levels = 6): Branch[] {
  let n = seed;
  const next = () => {
    n = (n * 16807) % 2147483647;
    return n / 2147483647;
  };
  const out: Branch[] = [{ parent: -1, length: height * 0.24, turn: -0.05, width: height * 0.05, level: 0 }];
  for (let i = 0; i < out.length && out.length < 420; i++) {
    const b = out[i]!;
    if (b.level >= levels) continue;
    const many = b.level === 0 ? 3 : next() < 0.35 ? 3 : 2;
    for (let k = 0; k < many; k++) {
      const spread = (k - (many - 1) / 2) * (0.75 - b.level * 0.03) + (next() - 0.5) * 0.5;
      out.push({ parent: i, length: b.length * (0.68 + next() * 0.2), turn: spread, width: Math.max(0.6, b.width * 0.62), level: b.level + 1 });
    }
  }
  return out;
}

/** Where each branch ends in a wind of `push` (0 calm, 1 a storm) that blows towards `side` (-1 left, 1 right). */
export function stand(tree: readonly Branch[], push: number, side: number, shake: (i: number) => number, into: Float64Array): Float64Array {
  // x, y and direction of the end of every branch, one after the other
  // the push grows faster than the speed, as the force does
  for (let i = 0; i < tree.length; i++) {
    const b = tree[i]!;
    const at = b.parent * 3;
    const [x, y, way] = b.parent < 0 ? [0, 0, 0] : [into[at]!, into[at + 1]!, into[at + 2]!];
    let angle = way + b.turn;
    // each branch turns towards where the wind goes, the thin ones more, and never beyond it
    const give = Math.min(0.7, push ** 1.6 * (0.13 + 0.11 * b.level));
    angle += (side * 1.5 - angle) * give * Math.abs(side) + shake(i) * push * 0.035 * b.level;
    into[i * 3] = x + Math.sin(angle) * b.length;
    into[i * 3 + 1] = y - Math.cos(angle) * b.length;
    into[i * 3 + 2] = angle;
  }
  return into;
}
