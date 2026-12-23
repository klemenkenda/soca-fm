// The electricity grid on a map: the lines by voltage, the substations small, the plants with their sign sized by MW.
import L from 'leaflet';
import { useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';

import { placeName } from '../../placeName';
import own from './entityMap.module.css';
import { lineColourOf, lineName, lineWidthOf, plantSize, powerOf, type Grid, type GridPlant } from './grid';
import { resolve, tipOf } from './Leaflet';
import css from './map.module.css';
import { isPlantKind, PLANT_GLYPHS, plantColour, typeWord } from './plants';

const PANE = 'grid';
/** As wide as a finger needs, not as thin as the line is. */
const TOUCH = 14;

function signOf(plant: GridPlant): HTMLElement {
  const size = plantSize(plant.power_mw);
  const kind = isPlantKind(plant.plant_kind) ? plant.plant_kind : 'other';
  const glyph = PLANT_GLYPHS[kind];
  const el = document.createElement('span');
  el.className = own.gridPlant!;
  el.dataset.unknown = plant.power_mw == null ? '1' : '';
  // the glyphs are constants of ours; nothing that comes from data goes into this markup
  el.innerHTML = `<svg width="${size}" height="${size}" viewBox="0 0 16 16" aria-hidden="true"><path fill="${plantColour(kind)}" fill-rule="${glyph.odd ? 'evenodd' : 'nonzero'}" transform="translate(8 8) scale(${5.4 / glyph.half}) translate(${-glyph.x} ${-glyph.y})" d="${glyph.d}"/></svg>`;
  return el;
}

export function useGridLayer(
  map: L.Map | null,
  grid: Grid | undefined,
  { dark, chosen, onPick }: { dark: boolean; chosen: number | null; onPick: (id: number) => void },
) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const marked = useRef(new Map<number, (on: boolean) => void>());
  const who = useRef(chosen);

  useEffect(() => {
    if (!map || !grid) return;
    const el = map.getContainer();
    const pane = map.getPane(PANE) ?? map.createPane(PANE);
    pane.style.zIndex = '420'; // over the ground, under the signs of the plants
    const renderer = L.svg({ pane: PANE });
    const strong = resolve('var(--fg)', el);
    const ground = resolve('var(--panel-solid)', el);
    const all = L.layerGroup();
    const marks = marked.current;
    const tip = (lines: string[]) => tipOf(lines);
    const hint: L.TooltipOptions = { direction: 'top', className: css.leafTip, sticky: true };

    // they come by voltage, the highest last and so on top
    for (const line of grid.lines) {
      const colour = resolve(lineColourOf(line.voltage_kv), el);
      const weight = lineWidthOf(line.voltage_kv);
      const shape = line.geometry as unknown as GeoJSON.GeoJsonObject;
      const drawn = L.geoJSON(shape, { pane: PANE, renderer, interactive: false, style: { color: colour, weight, opacity: 0.95 } } as L.GeoJSONOptions);
      const touch = L.geoJSON(shape, { pane: PANE, renderer, style: { color: colour, weight: TOUCH, opacity: 0 } } as L.GeoJSONOptions);
      touch.bindTooltip(tip([lineName(t, line), line.voltage_kv ? t('grid.lineOf', { kv: line.voltage_kv }) : t('entityType.power_line')]), hint);
      touch.on('click', () => onPick(line.entity_id));
      all.addLayer(drawn).addLayer(touch);
      marks.set(line.entity_id, (on) => drawn.setStyle(on ? { color: strong, weight: weight + 2.5 } : { color: colour, weight }));
    }
    for (const place of grid.substations) {
      const plain = { radius: 3, weight: 1.3, color: strong, fillColor: ground, fillOpacity: 1 };
      const dot = L.circleMarker([place.lat, place.lon], { pane: PANE, renderer, ...plain });
      dot.bindTooltip(tip([placeName(place.name, t), t('entityType.substation')]), { ...hint, sticky: false });
      dot.on('click', () => onPick(place.entity_id));
      all.addLayer(dot);
      marks.set(place.entity_id, (on) => dot.setStyle(on ? { fillColor: strong } : plain).setRadius(on ? 6 : plain.radius));
    }
    // the largest first: a small one beside it stays on top and can be reached
    for (const plant of [...grid.plants].sort((a, b) => (b.power_mw ?? 0) - (a.power_mw ?? 0))) {
      const size = plantSize(plant.power_mw);
      const words = [placeName(plant.name, t), typeWord(t, 'power_plant', plant.plant_kind), powerOf(t, lang, plant)];
      const marker = L.marker([plant.lat, plant.lon], {
        icon: L.divIcon({ className: own.gridMark, html: signOf(plant), iconSize: [size, size] }),
        zIndexOffset: 1000 - size * 10,
        keyboard: true,
      });
      marker.bindTooltip(tip(words), { ...hint, sticky: false, offset: [0, -size / 2] });
      marker.on('click', () => onPick(plant.entity_id));
      marker.on('add', () => {
        const node = marker.getElement();
        node?.setAttribute('aria-label', words.join(', '));
        if (node) node.dataset.gridPlant = String(plant.entity_id);
      });
      all.addLayer(marker);
      marks.set(plant.entity_id, (on) => marker.getElement()?.toggleAttribute('data-chosen', on));
    }
    all.addTo(map);
    if (who.current != null) marks.get(who.current)?.(true);
    return () => {
      all.remove();
      renderer.remove();
      marks.clear();
    };
  }, [map, grid, dark, onPick, t, lang]);

  useEffect(() => {
    if (who.current != null) marked.current.get(who.current)?.(false);
    who.current = chosen;
    if (chosen != null) marked.current.get(chosen)?.(true);
  }, [chosen]);
}
