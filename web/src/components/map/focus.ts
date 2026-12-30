// A map opened on one area, such as a municipality: what lies in it is shown as ever, its border is drawn, and
// everything around it is pale and empty. The maps of the whole country have no focus.
import { inside } from '../overview/geo';

type Geometry = { [key: string]: unknown };
/** west, south, east, north */
export type Box = [number, number, number, number];

export interface Focus {
  /** names what the page keeps in the browser, so that a choice here does not change the maps of the country */
  key: string;
  name: string;
  /** the entities whose places are asked for: the area itself, and those around it */
  own: number;
  around: number[];
  border: Geometry;
  neighbours: Geometry[];
  box: Box;
  /** the map is about the neighbours as well: they are not pale either */
  wide?: boolean;
}

/** The two corners that Leaflet takes: south-west, north-east. */
export const cornersOf = ([west, south, east, north]: Box): [[number, number], [number, number]] => [
  [south, west],
  [north, east],
];

/** Whether something belongs on the lists of the area; without a position it cannot be told, so it does not. */
export function lies(focus: Focus, at: { lon?: number | null; lat?: number | null }, wide = false): boolean {
  const { lon, lat } = at;
  if (lon == null || lat == null) return false;
  return inside(focus.border, lon, lat) || (wide && focus.neighbours.some((g) => inside(g, lon, lat)));
}

/** The areas that the map is about. */
export const partsOf = (focus: Focus): Geometry[] => [focus.border, ...(focus.wide ? focus.neighbours : [])];

function pointsOf(geometry: Geometry): number[][] {
  const c = geometry.coordinates;
  return geometry.type === 'MultiPolygon' ? (c as number[][][][]).flat(2) : geometry.type === 'Polygon' ? (c as number[][][]).flat() : [];
}

/** Whether a larger area, such as that of an official warning, reaches into this one. */
export function reaches(focus: Focus, geometry: Geometry | null | undefined): boolean {
  if (!geometry) return false;
  return (
    pointsOf(focus.border).some(([lon, lat]) => inside(geometry, lon!, lat!)) ||
    pointsOf(geometry).some(([lon, lat]) => inside(focus.border, lon!, lat!))
  );
}
