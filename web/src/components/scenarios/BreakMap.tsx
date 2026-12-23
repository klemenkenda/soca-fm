// The map of the most important roads: the closed places as thick lines, each with its number from the list beside it.
import 'leaflet/dist/leaflet.css';

import L from 'leaflet';
import { useEffect, useRef } from 'react';

import type { MapBase } from '../../api/queries';
import type { RoadBreak } from '../../api/scenarios';
import { useTheme } from '../../hooks';
import { BASEMAPS, resolve, rings } from '../map/Leaflet';
import { middleOf, radiusOf, spread } from './breaks';
import css from './breaks.module.css';

const SI = L.latLngBounds([45.42, 13.37], [46.88, 16.61]);

interface Props {
  base: MapBase | undefined;
  places: RoadBreak[];
  chosen: number;
  /** whether the map shows the chosen place from near */
  near: boolean;
  nameOf: (place: RoadBreak) => string;
  onPick: (rank: number) => void;
  label: string;
}

export default function BreakMap({ base, places, chosen, near, nameOf, onPick, label }: Props) {
  const [theme] = useTheme();
  const dark = theme === 'dark';
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const buttons = useRef(new Map<number, HTMLButtonElement>());
  const lines = useRef(new Map<number, L.GeoJSON>());
  const words = useRef({ nameOf, onPick });
  useEffect(() => {
    words.current = { nameOf, onPick };
  });

  useEffect(() => {
    if (!box.current) return;
    const m = L.map(box.current, { zoomSnap: 0.25, maxBounds: SI.pad(0.5), scrollWheelZoom: false });
    m.attributionControl.setPrefix(false);
    if (box.current.clientWidth > 0) m.fitBounds(SI);
    else m.setView(SI.getCenter(), 8);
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
    const tiles = L.tileLayer(BASEMAPS.muted.url(dark), { attribution: BASEMAPS.muted.attribution, maxZoom: BASEMAPS.muted.maxZoom }).addTo(m);
    return () => void tiles.remove();
  }, [dark]);

  useEffect(() => {
    const m = map.current;
    if (!m || !box.current) return;
    const edge = L.polygon(rings(base?.country).map((r) => [r]), { color: resolve('var(--map-edge)', box.current), weight: 1.4, fill: false, interactive: false }).addTo(m);
    return () => void edge.remove();
  }, [base, dark]);

  // the places; the marks stand beside each other where the roads lie close, with a line to the place
  useEffect(() => {
    const m = map.current;
    if (!m || !box.current) return;
    const group = L.layerGroup().addTo(m);
    const ink = resolve('var(--seq-5)', box.current);
    const leader = resolve('var(--fg)', box.current);
    const most = Math.max(...places.map((p) => p.people), 0);
    const marks: { at: L.LatLng; r: number; marker: L.Marker; line: L.Polyline }[] = [];
    const made = new Map<number, HTMLButtonElement>();
    const drawn = new Map<number, L.GeoJSON>();
    for (const p of places) {
      const at = middleOf(p.geometry);
      if (!at) continue;
      drawn.set(p.rank, L.geoJSON(p.geometry as unknown as GeoJSON.Geometry, { interactive: false, style: { color: ink, weight: 6, opacity: 0.9, lineCap: 'round' } }).addTo(group));
      const r = radiusOf(p.people, most);
      const button = document.createElement('button');
      button.type = 'button';
      button.className = css.mark!;
      button.textContent = String(p.rank);
      button.setAttribute('aria-label', words.current.nameOf(p));
      button.title = words.current.nameOf(p);
      button.addEventListener('click', () => words.current.onPick(p.rank));
      made.set(p.rank, button);
      const line = L.polyline([at, at], { color: leader, weight: 1.2, opacity: 0.6, interactive: false }).addTo(group);
      const icon = L.divIcon({ className: css.markBox, html: button, iconSize: [2 * r, 2 * r] });
      marks.push({ at: L.latLng(at), r, line, marker: L.marker(at, { icon, keyboard: false, interactive: false }).addTo(group) });
    }
    const arrange = () => {
      // inside the country's frame: a mark pushed over the edge of the map could not be read
      const [nw, se] = [m.latLngToLayerPoint(SI.getNorthWest()), m.latLngToLayerPoint(SI.getSouthEast())];
      const frame = { left: nw.x, top: nw.y, right: se.x, bottom: se.y };
      const spots = spread(marks.map(({ at, r }) => ({ ...m.latLngToLayerPoint(at), r })) as { x: number; y: number; r: number }[], frame);
      marks.forEach(({ at, marker, line }, i) => {
        const to = m.layerPointToLatLng([spots[i]!.x, spots[i]!.y]);
        marker.setLatLng(to);
        line.setLatLngs([at, to]);
      });
    };
    arrange();
    m.on('zoomend', arrange);
    buttons.current = made;
    lines.current = drawn;
    return () => {
      m.off('zoomend', arrange);
      group.remove();
    };
  }, [places, dark]);

  useEffect(() => {
    const m = map.current;
    if (!m || !box.current) return;
    for (const [rank, button] of buttons.current) {
      button.setAttribute('aria-pressed', String(rank === chosen));
      button.closest<HTMLElement>('.leaflet-marker-icon')?.style.setProperty('z-index', rank === chosen ? '1000' : '');
    }
    for (const [rank, line] of lines.current) line.setStyle({ color: resolve(rank === chosen ? 'var(--fg)' : 'var(--seq-5)', box.current), weight: rank === chosen ? 8 : 6 });
  }, [places, chosen, dark]);

  // the whole country, or the chosen place with its surroundings
  useEffect(() => {
    const m = map.current;
    if (!m || !box.current || box.current.clientWidth === 0) return;
    const line = near ? lines.current.get(chosen) : undefined;
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    m.fitBounds(line ? line.getBounds().pad(0.5) : SI, { maxZoom: 13, animate: !still });
  }, [near, chosen, places]);

  return <div ref={box} className={css.map} role="region" aria-label={label} />;
}
