// The marks of the supply areas of drinking water: one for each place, with a number where several areas share it.
import L from 'leaflet';
import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';

import { placeName } from '../../placeName';
import { tipOf } from './Leaflet';
import css from './map.module.css';
import { howOf, markOf, type WaterPlace } from './waterPlaces';
import own from './waterPlaces.module.css';

/** As wide as a finger needs, not as the mark is. */
const TOUCH = 26;

export function useWaterAreaLayer(
  map: L.Map | null,
  places: WaterPlace[],
  { chosen, onPick }: { chosen: string | null; onPick: (place: WaterPlace) => void },
) {
  const { t } = useTranslation();
  const nodes = useRef(new Map<string, HTMLElement>());
  // a new function to call is no reason to draw hundreds of marks again
  const pick = useRef(onPick);
  useEffect(() => {
    pick.current = onPick;
  }, [onPick]);
  useEffect(() => {
    if (!map || places.length === 0) return;
    const all = L.layerGroup();
    const known = nodes.current;
    for (const p of places) {
      const { square, full } = markOf(p.areas);
      const sign = document.createElement('span');
      sign.className = own.mark!;
      sign.dataset.square = String(square);
      sign.dataset.full = String(full);
      if (p.areas.length > 1) sign.textContent = String(p.areas.length);
      const one = p.areas[0]!;
      const words =
        p.areas.length > 1
          ? [t('waterAreas.several', { count: p.areas.length, place: one.place ?? '' }), t('waterAreas.approximate')]
          : [placeName(one.name, t), t(howOf(one).map((k) => `waterAreas.short.${k}`))];
      const marker = L.marker([p.lat, p.lon], {
        icon: L.divIcon({ className: own.touch, html: sign, iconSize: [TOUCH, TOUCH] }),
        zIndexOffset: p.areas.length * 10,
        keyboard: false, // hundreds of stops: the lists beside the map have the same areas
      });
      marker.bindTooltip(tipOf(words), { direction: 'top', offset: [0, -8], className: css.leafTip });
      marker.on('click', () => pick.current(p));
      marker.on('add', () => {
        const node = marker.getElement();
        if (!node) return;
        node.setAttribute('aria-hidden', 'true');
        node.dataset.waterPlace = p.key;
        known.set(p.key, node);
      });
      all.addLayer(marker);
    }
    all.addTo(map);
    return () => {
      all.remove();
      known.clear();
    };
  }, [map, places, t]);
  useEffect(() => {
    for (const [key, node] of nodes.current) node.toggleAttribute('data-chosen', key === chosen);
  }, [chosen, places, map, t]);
}
