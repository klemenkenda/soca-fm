// The official flood zones of one return period, as a layer of a map.
import { resolve } from './Leaflet';
import { VectorTiles, withinOf } from './vectorTiles';

/** Flood zones are drawn from this zoom of the map on: from afar they are too many. */
export const FLOODS_FROM = 11;

export type Flood = 'Q10' | 'Q100' | 'Q500' | 'valid';

/** The zones lie under what else is drawn on the map. */
export function floodTiles(
  scenario: Flood,
  el: Element,
  dark: boolean,
  { tint = 'var(--cat-1)', fill = 0.35, within }: { tint?: string; fill?: number; within?: number } = {},
): VectorTiles {
  const colour = resolve(tint, el);
  return new VectorTiles(
    {
      url: (z, x, y) => (z < FLOODS_FROM - 1 ? null : `/api/v1/tiles/floods/${z}/${x}/${y}.mvt?scenario=${scenario}${withinOf(within)}`),
      style: () => ({ colour, shape: 'circle', width: 0, fill }),
      halo: dark ? '#131e27' : '#ffffff',
    },
    { pane: 'overlayPane', zIndex: 1 },
  );
}
