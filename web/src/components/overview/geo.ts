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

/** Seven classes symmetric about zero: cold, a grey middle, warm. For temperatures. */
export function diverging(values: number[]): Classes {
  const m = nice(Math.max(1, ...values.map(Math.abs)));
  const edges = [-5, -3, -1, 1, 3, 5].map((k) => nice((k * m) / 7));
  return { edges, colours: DIV, classOf: classer(edges) };
}

/** Counts in powers of two: 1, 2–3, 4–7, 8–15, 16–31, 32 and more. */
export const HEAT = [1, 2, 3, 4, 5, 6].map((i) => `var(--heat-${i})`);
export const heatClass = (n: number) => Math.min(5, Math.floor(Math.log2(Math.max(1, n))));
export const HEAT_EDGES = [2, 4, 8, 16, 32];
