// The marks of the weather on the roads on a Leaflet map. A road is told for each direction, so two marks of a kind
// often lie on each other: those are one, and its popup has the lines of both.
import L from 'leaflet';
import { useEffect, type RefObject } from 'react';

import { useDrawnLink } from '../Link';
import css from './roadWeather.module.css';
import { roadSvg } from './svg';
import type { RoadPoint } from './useRoadWeather';

const REACH = 20; // pixels
const SIZE = 26;

export function useRoadLayer(map: RefObject<L.Map | null>, points: RoadPoint[] | undefined) {
  const link = useDrawnLink();
  useEffect(() => {
    const m = map.current;
    if (!m || !points?.length) return;
    if (!m.getPane('road-weather')) m.createPane('road-weather').style.zIndex = '612'; // above the cuts, below the alerts
    const group = L.layerGroup().addTo(m);
    const draw = () => {
      group.clearLayers();
      const marks: { at: L.Point; list: RoadPoint[] }[] = [];
      for (const p of points) {
        const at = m.project([p.lat, p.lon]);
        const near = marks.find((o) => o.list[0]!.kind === p.kind && o.at.distanceTo(at) < REACH);
        if (near) near.list.push(p);
        else marks.push({ at, list: [p] });
      }
      for (const { at, list } of marks) {
        const kind = list[0]!.kind;
        const icon = L.divIcon({ className: css.mark, html: roadSvg(kind), iconSize: [SIZE, SIZE] });
        const place = m.unproject(at);
        const marker = L.marker(place, { icon, pane: 'road-weather', riseOnHover: true });
        marker.on('click', () => {
          const el = document.createElement('div');
          el.className = css.popup!;
          for (const { id, line } of list) el.appendChild(document.createElement('p')).appendChild(link(`/events/${id}`, line));
          const room = m.latLngToContainerPoint(place).y - 70;
          L.popup({ maxWidth: 320, maxHeight: Math.max(110, Math.min(280, room)), offset: [0, -SIZE / 3], autoPanPaddingTopLeft: [50, 12] }).setLatLng(place).setContent(el).openOn(m);
        });
        marker.addTo(group);
        marker.getElement()?.setAttribute('aria-label', list.map((p) => p.line).join('. '));
        marker.getElement()?.setAttribute('data-road', kind);
      }
    };
    draw();
    m.on('zoomend', draw);
    return () => {
      m.off('zoomend', draw);
      group.remove();
    };
  }, [map, points, link]);
}
