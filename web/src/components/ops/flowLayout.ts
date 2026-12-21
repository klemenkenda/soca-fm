// The geometry of a flow diagram: nodes in columns, a band between two nodes as wide as what flows.
export type FlowNode = { id: string; column: number; records: number };
/** `group`: what a band is coloured by; bands of one group between two nodes are one band. */
export type FlowLink = { source: string; target: string; records: number; group?: string };

export type Box = FlowNode & { x: number; y: number; h: number };
export type Band = FlowLink & { path: string; key: string };

export const NODE_W = 12;
const GAP = 16; // between the nodes of a column: a line of text fits beside the thinnest node
const MIN_H = 3; // a node that would be thinner is still seen

/**
 * Where every node and band goes in a drawing of `width` by `height`. The nodes of a column are in the
 * order given (the largest first); one scale serves all columns, so heights compare across them.
 */
export function layout(nodes: FlowNode[], links: FlowLink[], width: number, height: number) {
  const columns = Math.max(1, ...nodes.map((n) => n.column + 1));
  const byColumn = Array.from({ length: columns }, (_, c) => nodes.filter((n) => n.column === c));
  // the scale that lets the fullest column fit with its gaps
  const scale = Math.min(
    ...byColumn.map((list) => {
      const total = list.reduce((sum, n) => sum + n.records, 0);
      return total > 0 ? (height - GAP * (list.length - 1)) / total : Infinity;
    }),
  );
  const k = Number.isFinite(scale) && scale > 0 ? scale : 0;
  const step = columns > 1 ? (width - NODE_W) / (columns - 1) : 0;
  const boxes = new Map<string, Box>();
  byColumn.forEach((list, c) => {
    let y = 0;
    for (const n of list) {
      const h = Math.max(MIN_H, n.records * k);
      boxes.set(n.id, { ...n, x: c * step, y, h });
      y += h + GAP;
    }
  });
  // a band leaves and enters at an offset of its own: the bands of a node are stacked in the order of
  // the node they go to (or come from), so they cross as little as stacking allows
  const out = new Map<string, number>();
  const into = new Map<string, number>();
  const start = new Map<string, number>();
  const keyOf = (l: FlowLink) => `${l.source}>${l.target}${l.group ? `>${l.group}` : ''}`;
  const group = (a: FlowLink, b: FlowLink) => (a.group ?? '').localeCompare(b.group ?? '');
  const sorted = [...links].filter((l) => boxes.has(l.source) && boxes.has(l.target));
  sorted.sort(
    (a, b) =>
      boxes.get(a.source)!.y - boxes.get(b.source)!.y || boxes.get(a.target)!.y - boxes.get(b.target)!.y || group(a, b),
  );
  for (const l of sorted) {
    start.set(keyOf(l), out.get(l.source) ?? 0);
    out.set(l.source, (out.get(l.source) ?? 0) + l.records * k);
  }
  const arriving = [...sorted].sort(
    (a, b) =>
      boxes.get(a.target)!.y - boxes.get(b.target)!.y || boxes.get(a.source)!.y - boxes.get(b.source)!.y || group(a, b),
  );
  const bands: Band[] = [];
  for (const l of arriving) {
    const a = boxes.get(l.source)!;
    const b = boxes.get(l.target)!;
    const w = Math.max(1, l.records * k);
    const y0 = a.y + (start.get(keyOf(l)) ?? 0);
    const y1 = b.y + (into.get(l.target) ?? 0);
    into.set(l.target, (into.get(l.target) ?? 0) + l.records * k);
    const x0 = a.x + NODE_W;
    const x1 = b.x;
    const mid = (x0 + x1) / 2;
    const r = (v: number) => Math.round(v * 10) / 10;
    bands.push({
      ...l,
      key: keyOf(l),
      path:
        `M${r(x0)},${r(y0)} C${r(mid)},${r(y0)} ${r(mid)},${r(y1)} ${r(x1)},${r(y1)} ` +
        `L${r(x1)},${r(y1 + w)} C${r(mid)},${r(y1 + w)} ${r(mid)},${r(y0 + w)} ${r(x0)},${r(y0 + w)} Z`,
    });
  }
  // the thinnest nodes are drawn thicker than their share, so a column may end below `height`
  const bottom = Math.max(height, ...[...boxes.values()].map((b) => b.y + b.h));
  return { boxes: [...boxes.values()], bands, columns, step, height: bottom };
}
