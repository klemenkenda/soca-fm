// Municipalities coloured by a number, and the single buildings of the chosen one. Leaflet draws it; loaded with
// the dashboard that shows it, not with every page.
import 'leaflet/dist/leaflet.css';

import L from 'leaflet';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { ExposedBuilding, MapBase } from '../../api/queries';
import { useTheme } from '../../hooks';
import { BASEMAPS, resolve, rings, tipOf, type Basemap } from '../map/Leaflet';
import mapCss from '../map/map.module.css';
import css from './exposure.module.css';

export interface Area {
  colour: string;
  /** the hazard's map says nothing here */
  unmapped: boolean;
  /** it says something for a part only */
  partly: boolean;
  tip: string[];
}

interface Props {
  base: MapBase | undefined;
  areas: Map<number, Area>;
  selected: number | null;
  onPick: (id: number | null) => void;
  buildings: (ExposedBuilding & { colour: string; tip: string[] })[];
  building: number | null;
  onBuilding: (id: number) => void;
  label: string;
}

const SI = L.latLngBounds([45.42, 13.37], [46.88, 16.61]);
const BASES: Basemap[] = ['muted', 'osm', 'imagery'];

export default function RiskMap({ base, areas, selected, onPick, buildings, building, onBuilding, label }: Props) {
  const { t } = useTranslation();
  const [theme] = useTheme();
  const dark = theme === 'dark';
  const [basemap, setBasemap] = useState<Basemap>('muted');
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const areaLayer = useRef<L.LayerGroup | null>(null);
  const houseLayer = useRef<L.LayerGroup | null>(null);
  const outlines = useRef(new Map<number, L.Polygon>());
  const calls = useRef({ onPick, onBuilding });
  useEffect(() => {
    calls.current = { onPick, onBuilding };
  });

  useEffect(() => {
    if (!box.current) return;
    const m = L.map(box.current, { zoomSnap: 0.25, maxBounds: SI.pad(0.5) });
    m.attributionControl.setPrefix(false);
    if (box.current.clientWidth > 0) m.fitBounds(SI);
    else m.setView(SI.getCenter(), 8);
    areaLayer.current = L.layerGroup().addTo(m);
    houseLayer.current = L.layerGroup().addTo(m);
    map.current = m;
    const seen = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => m.invalidateSize());
    seen?.observe(box.current);
    return () => {
      seen?.disconnect();
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const b = BASEMAPS[basemap];
    const tiles = L.tileLayer(b.url(dark), {
      attribution: b.attribution,
      maxZoom: b.maxZoom,
      referrerPolicy: 'strict-origin-when-cross-origin', // as on the map page: OpenStreetMap asks for it
    } as L.TileLayerOptions).addTo(m);
    return () => void tiles.remove();
  }, [basemap, dark]);

  useEffect(() => {
    const group = areaLayer.current;
    if (!group || !box.current) return;
    group.clearLayers();
    outlines.current.clear();
    const edge = resolve('var(--map-edge)', box.current);
    for (const m of base?.municipalities ?? []) {
      const area = areas.get(m.entity_id);
      const chosen = m.entity_id === selected;
      const shape = L.polygon(
        rings(m.geometry).map((r) => [r]),
        {
          color: chosen ? resolve('var(--fg)', box.current) : edge,
          weight: chosen ? 2.5 : 0.8,
          dashArray: area?.partly && !chosen ? '4 3' : undefined,
          fillColor: resolve(area && !area.unmapped ? area.colour : 'var(--dim)', box.current),
          // the chosen one is left open, so that its buildings and the background can be read
          fillOpacity: chosen ? 0.04 : !area || area.unmapped ? 0.3 : 0.72,
        },
      )
        .bindTooltip(tipOf(area?.tip ?? [m.name ?? '']), { sticky: true, className: mapCss.leafTip })
        .on('click', () => calls.current.onPick(m.entity_id));
      shape.addTo(group);
      outlines.current.set(m.entity_id, shape);
    }
    if (selected !== null) outlines.current.get(selected)?.bringToFront();
  }, [base, areas, selected, dark]);

  // the chosen municipality fills the map; without one the country does
  useEffect(() => {
    const m = map.current;
    if (!m || !box.current?.clientWidth) return;
    const shape = selected === null ? undefined : outlines.current.get(selected);
    m.fitBounds(shape ? shape.getBounds() : SI, { padding: [12, 12] });
  }, [selected, base]);

  useEffect(() => {
    const m = map.current;
    const group = houseLayer.current;
    if (!m || !group || !box.current || buildings.length === 0) return;
    // thousands of dots: on a canvas, in a pane of its own that is there only while there are buildings, because a
    // canvas takes the clicks of everything beneath it
    const pane = m.createPane('houses');
    pane.style.zIndex = '450';
    const renderer = L.canvas({ pane: 'houses' });
    const ring = dark ? '#131e27' : '#ffffff';
    // the worst are drawn last, so they lie on top
    for (const b of [...buildings].reverse()) {
      const chosen = b.building_id === building;
      L.circleMarker([b.lat, b.lon], {
        renderer,
        pane: 'houses',
        radius: chosen ? 9 : 4.5,
        color: chosen ? resolve('var(--fg)', box.current) : ring,
        weight: chosen ? 2.5 : 1,
        fillColor: resolve(b.colour, box.current),
        fillOpacity: 0.95,
      })
        .bindTooltip(tipOf(b.tip), { direction: 'top', className: mapCss.leafTip })
        .on('click', () => calls.current.onBuilding(b.building_id))
        .addTo(group);
    }
    return () => {
      group.clearLayers();
      renderer.remove();
      pane.remove();
    };
  }, [buildings, building, dark]);

  const found = buildings.find((b) => b.building_id === building);
  const lat = found?.lat;
  const lon = found?.lon;
  useEffect(() => {
    if (lat !== undefined && lon !== undefined && box.current?.clientWidth)
      map.current?.setView([lat, lon], Math.max(16, map.current.getZoom()));
  }, [lat, lon]);

  return (
    <div className={css.mapBox}>
      <div ref={box} className={mapCss.leaflet} role="region" aria-label={label} />
      <div className={mapCss.basemaps} role="group" aria-label={t('map.basemap')}>
        {BASES.map((b) => (
          <button key={b} type="button" aria-pressed={basemap === b} onClick={() => setBasemap(b)}>
            {t(`map.basemaps.${b}`)}
          </button>
        ))}
      </div>
      {selected !== null && (
        <button type="button" className={css.whole} onClick={() => onPick(null)}>
          {t('exposure.wholeCountry')}
        </button>
      )}
    </div>
  );
}
