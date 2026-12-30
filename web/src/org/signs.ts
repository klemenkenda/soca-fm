// The sign and the place of an event on the first page, the same on the map and in the list beside it.
import type { EventItem } from '../api/queries';
import { eventColour } from '../colours';
import { centreOf, GLYPHS } from '../components/board/marks';
import { signOf as signOnBoard } from './area/items';
import { areaAt, type Org } from './context';

/** As on the board, which has no outages of the grid and no roadworks. */
export function signOf(e: EventItem): { d: string; colour: string } {
  if (e.type.startsWith('grid_outage')) return { ...signOnBoard({ ...e, type: 'power_cut' }), colour: eventColour('grid_outage') };
  if (e.type.startsWith('roadworks')) return { d: GLYPHS.closure, colour: eventColour('roadworks') };
  return signOnBoard(e);
}

/** Where it stands on the map: one of which only the municipality is known in the middle of it, one from elsewhere nowhere. */
export function placeOf(org: Org, { lon, lat, entity_id }: Pick<EventItem, 'lon' | 'lat' | 'entity_id'>): [number, number] | null {
  if (lon != null && lat != null) return areaAt(org, { lon, lat }) ? [lon, lat] : null;
  const area = [org.municipality, ...org.neighbours].find((a) => a.entity_id === entity_id);
  return area ? centreOf(area.geometry) : null;
}
