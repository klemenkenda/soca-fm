// Dangerous weather on the road as a mark: what lies in the way of a driver, as the road operator tells it.
import type { RoadWeather } from '../../eventLine';

/** Weather that the operator does not name more closely is a mark too: an exclamation. */
export type RoadMark = RoadWeather | 'other';

/** On a grid of 24, drawn as lines, as those of the board. */
export const ROAD_GLYPHS: Record<RoadMark, string> = {
  fog: 'M6.500 12a4 4 0 0 1 .4-7.900A5.500 5.500 0 0 1 17 6a3.300 3.300 0 0 1 1.500 6M4 16h13M8 20h12',
  snow: 'M12 3v18M4.200 7.500l15.600 9M19.800 7.500l-15.600 9M9.500 4.500 12 7l2.500-2.500M9.500 19.500 12 17l2.500 2.500',
  ice: 'M3 4h18M5 4l2 10 2-10M10 4l2.500 16L15 4M16 4l1.500 8L19 4',
  wind: 'M3 9h11a3 3 0 1 0-3-3M3 13h15a3 3 0 1 1-3 3M3 17h7',
  water: 'M2 9c3.300-3 6.600 3 10 0s6.600 3 10 0M2 15.500c3.300-3 6.600 3 10 0s6.600 3 10 0',
  other: 'M12 4v10M12 19v.2',
};
/** In the order of a legend. */
export const ROAD_MARKS = Object.keys(ROAD_GLYPHS) as RoadMark[];
