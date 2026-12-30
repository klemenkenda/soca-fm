// A layer of entities of some types on a map. A new choice of types is a new layer: the one before
// stays until the new one is drawn, so the map is never empty while it waits.
import type L from 'leaflet';
import { useEffect, useRef, useState, type RefObject } from 'react';

import { lookOf } from './entityKinds';
import { glyphOf } from './glyphs';
import { resolve } from './Leaflet';
import { isPlantKind, PLANT_GLYPHS, PLANT_KINDS, plantColour, type PlantKind } from './plants';
import { VectorTiles, withinOf } from './vectorTiles';

/** Several boxes ticked one after another are one question. */
const WAIT_MS = 200;
/** Areas that something serves: an edge and hardly any inside, as the areas of administration. */
const OUTLINED = new Set(['catchment', 'supply_area']);

/** The large power plants are drawn larger than the small ones, and so with their symbol also from afar. */
const LARGE = 1.35;

/** Lines of water are thin from afar, where there are many of them; others keep their width. */
export function lineWidth(group: string, zoom: number): number {
  if (group !== 'water') return 1.8;
  return zoom < 9 ? 0.7 : zoom < 11 ? 1 : zoom < 13 ? 1.4 : 1.8;
}

/** What is not drawn while these kinds of power plants are off. */
function hiding(plantsOff: string) {
  const off = new Set<unknown>(plantsOff.split(','));
  return (p: { plant?: unknown }) => p.plant != null && off.has(p.plant);
}

export function useEntityLayer(
  map: L.Map | null,
  types: string,
  { dark, chosen, zIndex, plantsOff = '', within }: { dark: boolean; chosen: number | null; zIndex: number; plantsOff?: string; within?: number },
): { layer: RefObject<VectorTiles | null>; busy: boolean } {
  const layer = useRef<VectorTiles | null>(null);
  const before = useRef<VectorTiles[]>([]);
  const who = useRef(chosen);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    who.current = chosen;
    layer.current?.choose(chosen);
  }, [chosen]);

  // what is switched off is only not drawn: the tiles have all kinds
  const without = useRef(plantsOff);
  useEffect(() => {
    without.current = plantsOff;
    layer.current?.hide(hiding(plantsOff));
  }, [plantsOff]);

  useEffect(() => {
    if (!map) return;
    const drop = () => {
      before.current.forEach((l) => l.remove());
      before.current = [];
    };
    const timer = setTimeout(() => {
      if (types === '') {
        drop();
        setBusy(false);
        return;
      }
      const el = map.getContainer();
      const colours = new Map(types.split(',').map((c) => [c, resolve(lookOf(c).colour, el)]));
      const plants = Object.fromEntries(PLANT_KINDS.map((k) => [k, resolve(plantColour(k), el)])) as Record<PlantKind, string>;
      const next = new VectorTiles(
        {
          url: (z, x, y) => `/api/v1/tiles/entities/${z}/${x}/${y}.mvt?types=${types}&v=2${withinOf(within)}`,
          // `v`: a tile that a browser kept from before the kinds of plants is not the one asked for
          hidden: hiding(without.current),
          style: (p, zoom) => {
            const type = String(p.type);
            const look = lookOf(type);
            const plant = isPlantKind(p.plant) ? p.plant : null;
            // the shape of a lake that comes and goes is its largest extent, not water that is there
            const changes = p.changes === true;
            const border = changes || look.group === 'areas' || OUTLINED.has(type);
            return {
              colour: plant ? plants[plant] : (colours.get(type) ?? '#888'),
              shape: look.shape,
              dash: changes ? [5, 4] : look.dash,
              hollow: changes,
              width: border ? 1.2 : lineWidth(look.group, zoom),
              fill: border ? 0.03 : look.flat ? 0.45 : 0.12,
              glyph: plant ? PLANT_GLYPHS[plant] : glyphOf(type),
              scale: type === 'power_plant' ? LARGE : 1,
              // from afar the many solar plants are dots, the others keep their symbols: a dot is a solar one
              always: plant !== null && plant !== 'solar',
              flat: look.flat && !changes,
            };
          },
          halo: dark ? '#131e27' : '#ffffff',
          chosen: who.current,
          strong: resolve('var(--fg)', el),
        },
        { pane: 'overlayPane', zIndex },
      );
      next.on('loading', () => setBusy(true));
      next.on('load', () => {
        setBusy(false);
        drop();
      });
      next.addTo(map);
      layer.current = next;
    }, WAIT_MS);
    return () => {
      clearTimeout(timer);
      if (!layer.current) return;
      layer.current.off('loading load');
      layer.current.halt();
      before.current.push(layer.current);
      layer.current = null;
    };
  }, [map, types, dark, zIndex, within]);

  return { layer, busy };
}
