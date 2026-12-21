// A map of Slovenia drawn without tiles: degrees to SVG units, GeoJSON to paths, values to classes.
export const BOX = { west: 13.35, east: 16.65, south: 45.4, north: 46.9 };
const K = Math.cos((46.15 * Math.PI) / 180); // a degree of longitude is this much of one of latitude here
export const WIDTH = 1000;
const S = WIDTH / ((BOX.east - BOX.west) * K);
export const HEIGHT = Math.round((BOX.north - BOX.south) * S);

export const project = (lon: number, lat: number): [number, number] => [
  (lon - BOX.west) * K * S,
  (BOX.north - lat) * S,
];
export const unproject = (x: number, y: number): [number, number] => [BOX.west + x / (K * S), BOX.north - y / S];
export const inBox = (lon: number, lat: number) =>
  lon >= BOX.west && lon <= BOX.east && lat >= BOX.south && lat <= BOX.north;

type Position = number[];
type Geometry = { [key: string]: unknown };

function ring(points: Position[], close: boolean): string {
  let d = '';
  points.forEach(([lon, lat], i) => {
    const [x, y] = project(lon!, lat!);
    d += `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return close ? `${d}Z` : d;
}

/** The SVG path of a GeoJSON geometry: polygons closed, lines open. */
export function pathOf(geometry: Geometry | null | undefined): string {
  if (!geometry) return '';
  const c = geometry.coordinates;
  switch (geometry.type as string) {
    case 'Polygon':
      return (c as Position[][]).map((r) => ring(r, true)).join('');
    case 'MultiPolygon':
      return (c as Position[][][]).flatMap((p) => p.map((r) => ring(r, true))).join('');
    case 'LineString':
      return ring(c as Position[], false);
    case 'MultiLineString':
      return (c as Position[][]).map((r) => ring(r, false)).join('');
    case 'GeometryCollection':
      return ((geometry.geometries as Geometry[] | undefined) ?? []).map(pathOf).join('');
    default:
      return '';
  }
}

/** Two significant digits: class edges people can read. */
function nice(value: number): number {
  if (value === 0) return 0;
  const step = 10 ** (Math.floor(Math.log10(Math.abs(value))) - 1);
  return Math.round(value / step) * step;
}

export interface Classes {
  /** upper edges of every class but the last */
  edges: number[];
  /** a colour token per class */
  colours: string[];
  classOf: (value: number) => number;
}

const SEQ = [1, 2, 3, 4, 5, 6].map((i) => `var(--seq-${i})`);
const DIV = [1, 2, 3, 4, 5, 6, 7].map((i) => `var(--div-${i})`);

function classer(edges: number[]) {
  return (value: number) => {
    let i = 0;
    while (i < edges.length && value >= edges[i]!) i++;
    return i;
  };
}

/** Classes by quantiles in one hue, light to dark: a few large values do not wash out the rest. */
export function sequential(values: number[]): Classes {
  const sorted = [...values].sort((a, b) => a - b);
  const at = (q: number) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] ?? 0;
  const edges = [...new Set([1, 2, 3, 4, 5].map((i) => nice(at(i / 6))))].filter((e) => e > (sorted[0] ?? 0));
  const n = edges.length + 1;
  const colours = Array.from({ length: n }, (_, i) => SEQ[n === 1 ? 2 : Math.round((i * 5) / (n - 1))]!);
  return { edges, colours, classOf: classer(edges) };
}

const quantile = (sorted: number[], q: number) =>
  sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] ?? 0;

/**
 * The values a scale may be drawn from: inside the quantity's valid range and, where the values
 * gather around a typical one (`near`: temperatures), not far from the others (more than eight median
 * deviations from the median: a broken sensor, not weather). Amounts (snow, rain, discharge) are
 * mostly zero or small with a few large ones, and those large ones are the news: they are kept.
 */
export function plausible(
  values: number[],
  validMin?: number | null,
  validMax?: number | null,
  near = true,
): (v: number) => boolean {
  const inRange = (v: number) => (validMin == null || v >= validMin) && (validMax == null || v <= validMax);
  if (!near) return inRange;
  const sorted = values.filter(inRange).sort((a, b) => a - b);
  if (sorted.length < 8) return inRange;
  const median = quantile(sorted, 0.5);
  const mad = quantile(
    sorted.map((v) => Math.abs(v - median)).sort((a, b) => a - b),
    0.5,
  );
  const reach = 8 * Math.max(mad, (quantile(sorted, 0.9) - quantile(sorted, 0.1)) / 10, 1e-9);
  return (v: number) => inRange(v) && Math.abs(v - median) <= reach;
}

/**
 * Classes at even steps (0.5, 1, 2, 5 or 10) over the middle 90 % of the values, cold below zero and
 * warm above it, grey for the class around zero. For temperatures: the edges are numbers people use,
 * and zero is always an edge when the values reach both sides.
 */
export function diverging(values: number[]): Classes {
  const sorted = [...values].sort((a, b) => a - b);
  const lo = quantile(sorted, 0.05);
  const hi = quantile(sorted, 0.95);
  const step = [0.5, 1, 2, 2.5, 5, 10, 20].find((s) => (hi - lo) / s <= 6) ?? 50;
  let first = Math.floor(lo / step) * step;
  // a value below zero, even a single one, gets a cold class of its own
  if ((sorted[0] ?? 0) < 0 && first >= 0) first = -step;
  const edges: number[] = [];
  for (let e = first + step; e <= Math.max(hi, step) + 1e-9 && edges.length < 6; e += step)
    edges.push(Math.round(e * 100) / 100);
  if (edges.length === 0) edges.push(Math.round((first + step) * 100) / 100);
  const far = Math.max(Math.abs(first), Math.abs(edges.at(-1)! + step), step);
  // six blue shades below zero, six orange above, grey for a class that holds zero
  const colours = Array.from({ length: edges.length + 1 }, (_, i) => {
    const from = i === 0 ? first : edges[i - 1]!;
    const to = i === edges.length ? edges.at(-1)! + step : edges[i]!;
    if (from < 0 && to > 0) return DIV[3]!;
    const mid = (from + to) / 2;
    const k = Math.min(6, Math.max(1, Math.ceil((6 * Math.abs(mid)) / far)));
    return mid < 0 ? `var(--seq-${k})` : `var(--heat-${k})`;
  });
  return { edges, colours, classOf: classer(edges) };
}

/** Classes at even steps over the middle 90 % of the values, in one hue light to dark: for a
 * quantity that is never near zero (water temperature), where quantiles would split hairs. */
export function even(values: number[]): Classes {
  const sorted = [...values].sort((a, b) => a - b);
  const lo = quantile(sorted, 0.05);
  const hi = quantile(sorted, 0.95);
  const step = [0.2, 0.5, 1, 2, 2.5, 5, 10, 20, 50, 100].find((s) => (hi - lo) / s <= 5) ?? 200;
  const first = Math.floor(lo / step) * step;
  const edges: number[] = [];
  for (let e = first + step; e <= hi + 1e-9 && edges.length < 5; e += step) edges.push(Math.round(e * 100) / 100);
  const n = edges.length + 1;
  const colours = Array.from({ length: n }, (_, i) => SEQ[n === 1 ? 2 : Math.round((i * 5) / (n - 1))]!);
  return { edges, colours, classOf: classer(edges) };
}

/** The top of a bar scale: a round number near the largest values shown (the 95th percentile). */
export function barTop(values: number[]): number {
  const sorted = values.filter((v) => v > 0).sort((a, b) => a - b);
  const top = quantile(sorted, 0.95) || 1;
  return [1, 2, 2.5, 5, 10].map((m) => m * 10 ** Math.floor(Math.log10(top))).find((x) => x >= top) ?? top;
}

/** Counts in powers of two: 1, 2–3, 4–7, 8–15, 16–31, 32 and more. */
export const HEAT = [1, 2, 3, 4, 5, 6].map((i) => `var(--heat-${i})`);
export const heatClass = (n: number) => Math.min(5, Math.floor(Math.log2(Math.max(1, n))));
export const HEAT_EDGES = [2, 4, 8, 16, 32];
