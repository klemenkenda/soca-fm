// The map of a scenario: municipalities coloured by a number, the outline, the facilities; and, in the form, the
// drawing of an outline by clicks. Leaflet draws it; loaded with the pages that show it.
import 'leaflet/dist/leaflet.css';

import L from 'leaflet';
import { useEffect, useRef } from 'react';

import type { MapBase } from '../../api/queries';
import { useTheme } from '../../hooks';
import { BASEMAPS, resolve, rings, tipOf } from '../map/Leaflet';
import mapCss from '../map/map.module.css';
import css from './scenarios.module.css';

export type Point = [lon: number, lat: number];
export type Shape = { type: string; coordinates: unknown };

export interface Facility {
  id: number;
  shape: Shape;
  /** false: near the outline, its position is not exact */
  inside: boolean;
  tip: string[];
}

interface Props {
  base: MapBase | undefined;
  areas?: Map<number, { colour: string; tip: string[] }>;
  outline?: Shape | null;
  facilities?: Facility[];
  /** Corners of the outline that is being drawn; with `onDraw` a click adds one. */
  drawn?: Point[];
  onDraw?: (point: Point) => void;
  label: string;
}

const SI = L.latLngBounds([45.42, 13.37], [46.88, 16.61]);
const NO_AREAS: NonNullable<Props['areas']> = new Map();
const NONE: never[] = [];

export default function ScenarioMap({
  base,
  areas = NO_AREAS,
  outline,
  facilities = NONE,
  drawn = NONE,
  onDraw,
  label,
}: Props) {
  const [theme] = useTheme();
  const dark = theme === 'dark';
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const draw = useRef(onDraw);
  useEffect(() => {
    draw.current = onDraw;
  });

  useEffect(() => {
    if (!box.current) return;
    const m = L.map(box.current, { zoomSnap: 0.25, maxBounds: SI.pad(0.5), preferCanvas: true });
    m.attributionControl.setPrefix(false);
    if (box.current.clientWidth > 0) m.fitBounds(SI);
    else m.setView(SI.getCenter(), 8);
    m.on('click', (e) => draw.current?.([Number(e.latlng.lng.toFixed(5)), Number(e.latlng.lat.toFixed(5))]));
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
    const tiles = L.tileLayer(BASEMAPS.muted.url(dark), {
      attribution: BASEMAPS.muted.attribution,
      maxZoom: BASEMAPS.muted.maxZoom,
    }).addTo(m);
    return () => void tiles.remove();
  }, [dark]);

  useEffect(() => {
    const m = map.current;
    if (!m || !box.current) return;
    const group = L.layerGroup().addTo(m);
    const edge = resolve('var(--map-edge)', box.current);
    for (const place of base?.municipalities ?? []) {
      const area = areas.get(place.entity_id);
      const shape = L.polygon(
        rings(place.geometry).map((r) => [r]),
        {
          color: edge,
          weight: 0.8,
          fillColor: area ? resolve(area.colour, box.current) : undefined,
          fillOpacity: area ? 0.65 : 0,
          interactive: area !== undefined,
        },
      ).addTo(group);
      if (area) shape.bindTooltip(tipOf(area.tip), { sticky: true, className: mapCss.leafTip });
    }
    return () => void group.remove();
  }, [base, areas, dark]);

  // the outline and the facilities lie above the municipalities; the map moves to them
  useEffect(() => {
    const m = map.current;
    if (!m || !box.current) return;
    const group = L.featureGroup().addTo(m);
    const ink = resolve('var(--fg)', box.current);
    const accent = resolve('var(--accent)', box.current);
    if (outline) {
      L.geoJSON(outline as GeoJSON.Geometry, {
        interactive: false,
        style: { color: ink, weight: 2, fillColor: accent, fillOpacity: 0.08 },
      }).addTo(group);
    }
    for (const f of facilities) {
      const style = { color: ink, weight: 1.5, fillColor: accent, fillOpacity: f.inside ? 0.95 : 0.15 };
      L.geoJSON(f.shape as GeoJSON.Geometry, {
        style,
        pointToLayer: (_, at) => L.circleMarker(at, { ...style, radius: 6 }),
      })
        .bindTooltip(tipOf(f.tip), { sticky: true, className: mapCss.leafTip })
        .addTo(group);
    }
    if (box.current.clientWidth > 0) {
      const around = L.latLngBounds([]);
      group.eachLayer((layer) => around.extend((layer as L.GeoJSON).getBounds()));
      for (const place of base?.municipalities ?? []) {
        if (areas.has(place.entity_id))
          for (const r of rings(place.geometry)) around.extend(L.latLngBounds(r as L.LatLng[]));
      }
      if (around.isValid()) m.fitBounds(around, { padding: [24, 24], maxZoom: 15 });
    }
    return () => void group.remove();
  }, [base, areas, outline, facilities, dark]);

  useEffect(() => {
    const m = map.current;
    if (!m || !box.current || drawn.length === 0) return;
    const group = L.layerGroup().addTo(m);
    const accent = resolve('var(--accent)', box.current);
    const at = drawn.map(([lon, lat]) => [lat, lon] as L.LatLngTuple);
    const style = { color: accent, weight: 2.5, fillOpacity: 0.15, interactive: false };
    (at.length > 2 ? L.polygon(at, style) : L.polyline(at, style)).addTo(group);
    // a corner is marked while there are few: a copied outline may have thousands
    if (at.length <= 200)
      for (const p of at)
        L.circleMarker(p, {
          radius: 4,
          color: accent,
          fillColor: '#ffffff',
          fillOpacity: 1,
          weight: 2,
          interactive: false,
        }).addTo(group);
    return () => void group.remove();
  }, [drawn, dark]);

  return <div ref={box} className={css.map} data-drawing={onDraw ? '' : undefined} role="region" aria-label={label} />;
}
