// A layer of entities of some types on a map. A new choice of types is a new layer: the one before
// stays until the new one is drawn, so the map is never empty while it waits.
import type L from 'leaflet';
import { useEffect, useRef, useState, type RefObject } from 'react';

import { lookOf } from './entityKinds';
import { resolve } from './Leaflet';
import { VectorTiles } from './vectorTiles';

/** Several boxes ticked one after another are one question. */
const WAIT_MS = 200;

export function useEntityLayer(
  map: L.Map | null,
  types: string,
  { dark, chosen, zIndex }: { dark: boolean; chosen: number | null; zIndex: number },
): { layer: RefObject<VectorTiles | null>; busy: boolean } {
  const layer = useRef<VectorTiles | null>(null);
  const before = useRef<VectorTiles[]>([]);
  const who = useRef(chosen);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    who.current = chosen;
    layer.current?.choose(chosen);
  }, [chosen]);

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
      const next = new VectorTiles(
        {
          url: (z, x, y) => `/api/v1/tiles/entities/${z}/${x}/${y}.mvt?types=${types}`,
          style: (p) => {
            const type = String(p.type);
            const look = lookOf(type);
            const border = look.group === 'areas';
            return {
              colour: colours.get(type) ?? '#888',
              shape: look.shape,
              dash: look.dash,
              width: border ? 1 : 1.8,
              fill: border ? 0.03 : 0.12,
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
  }, [map, types, dark, zIndex]);

  return { layer, busy };
}
