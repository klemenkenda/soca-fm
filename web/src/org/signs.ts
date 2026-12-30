// How an event is drawn in a portal, on its maps, on the board and in the lists: a sign in the colour of its kind.
import type { EventItem } from '../api/queries';
import { eventColour, quakeColour } from '../colours';
import { centreOf, GLYPHS, kindOf } from '../components/board/marks';
import { ROAD_GLYPHS } from '../components/roadWeather/glyphs';
import { roadWeather } from '../eventLine';
import { groupOfImportant } from '../important';
import { areaAt, type Org } from './context';

const BOLT = 'M13 2 5 13.500h5.500L9.500 22 19 9.500h-6z';

export function signOf(e: EventItem): { d: string; colour: string } {
  if (e.type === 'earthquake') return { d: GLYPHS.quake, colour: quakeColour(e.magnitude) };
  const group = groupOfImportant(e.type) ?? (e.type.startsWith('roadworks') ? 'roadworks' : e.type);
  const colour = eventColour(group);
  if (group === 'power_cut' || group === 'grid_outage') return { d: BOLT, colour };
  const kind = kindOf(e);
  if (kind) return { d: GLYPHS[kind], colour };
  return { d: group === 'roadworks' ? GLYPHS.closure : ROAD_GLYPHS[(e.type === 'weather_condition' && roadWeather(e)) || 'other'], colour };
}

/** Where it stands on the map: one of which only the municipality is known in the middle of it, one from elsewhere nowhere. */
export function placeOf(org: Org, { lon, lat, entity_id }: Pick<EventItem, 'lon' | 'lat' | 'entity_id'>): [number, number] | null {
  if (lon != null && lat != null) return areaAt(org, { lon, lat }) ? [lon, lat] : null;
  const area = [org.municipality, ...org.neighbours].find((a) => a.entity_id === entity_id);
  return area ? centreOf(area.geometry) : null;
}
