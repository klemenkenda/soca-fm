// A map opened on one area, such as a municipality: what lies in it is shown as ever, its border is drawn, and
// everything around it is pale and empty. The maps of the whole country have no focus.
import { centreOf } from '../board/marks';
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

/** Whether an official warning, which is for a whole region, is one for this area: when the region holds its middle, or
 * that of a neighbour where the map is about them too. A region next door only touches the area. */
export function warned(focus: Focus, geometry: Geometry | null | undefined): boolean {
  if (!geometry) return false;
  return partsOf(focus).some((part) => {
    const middle = centreOf(part);
    return middle !== null && inside(geometry, middle[0], middle[1]);
  });
}
