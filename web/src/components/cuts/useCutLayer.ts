// The marks of the power cuts on a Leaflet map. Those near each other on the screen are one mark, so the groups are
// made anew at every zoom. The popup belongs to the map and not to a mark: new data do not close what somebody reads.
import L from 'leaflet';
import { useEffect, useRef, type RefObject } from 'react';

import { useDrawnLink } from '../Link';
import { grouped, STATES, type CutState } from './cuts';
import { cutClass, cutSvg } from './cutSvg';
import css from './cuts.module.css';

export interface CutPoint {
  id: number;
  lon: number;
  lat: number;
  state: CutState;
  near: boolean;
  /** what it is, as a line of its own (plain text) */
  line: string;
}
export interface CutWords {
  /** the headings of the popup, and what a mark is called */
  now: (n: number) => string;
  announced: (n: number) => string;
  near: string;
}

const REACH = 26; // pixels
const SIZE: Record<CutState, number> = { unplanned: 32, planned: 27, announced: 24 };

/** Names come from data, so they go in as text, never as HTML. */
function popupOf(list: CutPoint[], words: CutWords, link: ReturnType<typeof useDrawnLink>): HTMLElement {
  const el = document.createElement('div');
  el.className = css.popup!;
  const part = (title: (n: number) => string, some: CutPoint[]) => {
    if (some.length === 0) return;
    const head = document.createElement('b');
    head.textContent = title(some.length);
    const ul = document.createElement('ul');
    for (const c of some) {
      const li = document.createElement('li');
      li.appendChild(link(`/events/${c.id}`, c.line));
      if (c.near) {
        const small = document.createElement('small');
        small.textContent = words.near;
        li.appendChild(small);
      }
      ul.appendChild(li);
    }
    el.append(head, ul);
  };
  part(words.now, list.filter((c) => c.state !== 'announced'));
  part(words.announced, list.filter((c) => c.state === 'announced'));
  return el;
}

export function useCutLayer(map: RefObject<L.Map | null>, cuts: CutPoint[] | undefined, words: CutWords | undefined) {
  const layer = useRef<L.LayerGroup | null>(null);
  const link = useDrawnLink();
  useEffect(() => {
    const m = map.current;
    if (!m || !words) return;
    if (!m.getPane('cuts')) m.createPane('cuts').style.zIndex = '610'; // above the places, below the alerts
    const group = (layer.current = L.layerGroup().addTo(m));
    const draw = () => {
      group.clearLayers();
      const points = (cuts ?? []).map((c) => ({ ...c, ...pick(m.project([c.lat, c.lon])) }));
      const marks = grouped(points, REACH).sort((a, b) => STATES.indexOf(b.state) - STATES.indexOf(a.state));
      for (const g of marks) {
        const size = SIZE[g.state];
        const on = g.list.filter((c) => c.state !== 'announced').length;
        const name = [on > 0 && words.now(on), on < g.list.length && words.announced(g.list.length - on)].filter(Boolean).join('. ');
        const icon = L.divIcon({
          className: `${css.mark} ${cutClass(g.state)}`,
          html: cutSvg(g.near) + (g.n > 1 ? `<span class="${css.count}">${g.n}</span>` : ''),
          iconSize: [size, size],
        });
        const at = m.unproject([g.x, g.y]);
        const marker = L.marker(at, { icon, pane: 'cuts', riseOnHover: true, zIndexOffset: 1000 * (2 - STATES.indexOf(g.state)) });
        marker.on('click', () => {
          const room = m.latLngToContainerPoint(at).y - 70; // over the mark: a phone's map cannot always be moved down
          L.popup({ maxWidth: 320, maxHeight: Math.max(110, Math.min(280, room)), offset: [0, -size / 3], autoPanPaddingTopLeft: [50, 12] }).setLatLng(at).setContent(popupOf(g.list, words, link)).openOn(m);
        });
        marker.addTo(group);
        marker.getElement()?.setAttribute('aria-label', name);
        marker.getElement()?.setAttribute('data-cut', g.state);
      }
    };
    draw();
    m.on('zoomend', draw);
    return () => {
      m.off('zoomend', draw);
      group.remove();
    };
  }, [map, cuts, words, link]);
}

const pick = ({ x, y }: L.Point) => ({ x, y });
