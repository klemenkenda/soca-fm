// The normal map of the site under the board: the municipality with its neighbours, and on it each thing at its place
// with what it says written beside it, where there is room. The words are laid out anew when the map has moved.
import type L from 'leaflet';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { useMapBase } from '../../api/queries';
import { centreOf } from '../../components/board/marks';
import { LeafletMap } from '../../components/map/Leaflet';
import { useTheme } from '../../hooks';
import { useOrg } from '../context';
import { useFocus } from '../maps/focusOf';
import css from './area.module.css';
import { atEdge, placeNames, spread, type Rect } from './layout';

export interface Item {
  key: string;
  lon: number;
  lat: number;
  /** what stands at the place itself */
  mark: ReactNode;
  /** what is written beside it, where there is room */
  card?: ReactNode;
  /** half the size of the mark, in the letters of the map */
  half?: number;
  /** a mark that a card may cover: one of many, less important than the words */
  soft?: boolean;
  /** what stands at the edge in place of the mark when the place is beyond it: an arrow that comes from there */
  beyond?: ReactNode;
}
const NONE: never[] = [];
const nothing = () => undefined;

/** `items`: the first are the most important. */
export function AreaMap({ items, label }: { items: Item[]; label: string }) {
  const org = useOrg();
  const own = useFocus();
  // it opens on the municipality itself; of the neighbours is seen what lies beside it
  const focus = useMemo(() => ({ ...own, wide: true }), [own]);
  const [theme] = useTheme();
  const base = useMapBase();
  const over = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<L.Map | null>(null);
  const [view, setView] = useState({ w: 0, h: 0, em: 14, turn: 0 });
  const [moving, setMoving] = useState(false);
  const [sizes, setSizes] = useState<Record<string, [number, number]>>({});

  useEffect(() => {
    if (!map) return;
    const look = () => {
      const { x: w, y: h } = map.getSize();
      const em = over.current ? parseFloat(getComputedStyle(over.current).fontSize) || 14 : 14;
      setMoving(false);
      setView((v) => ({ w, h, em, turn: v.turn + 1 }));
    };
    const away = () => setMoving(true);
    const first = requestAnimationFrame(look);
    map.on('movestart zoomstart', away).on('moveend zoomend resize', look);
    return () => {
      cancelAnimationFrame(first);
      map.off('movestart zoomstart', away).off('moveend zoomend resize', look);
    };
  }, [map]);

  // the cards are as large as their words: measured where they are drawn
  useEffect(() => {
    const el = over.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const cards = [...el.querySelectorAll<HTMLElement>('[data-card]')];
    const seen = new ResizeObserver(() => {
      const found = Object.fromEntries(cards.map((c) => [c.dataset.card!, [c.offsetWidth, c.offsetHeight] as [number, number]]));
      setSizes((was) => (JSON.stringify(was) === JSON.stringify(found) ? was : found));
    });
    cards.forEach((c) => seen.observe(c));
    return () => seen.disconnect();
  }, [items, view]);

  const { w, h, em } = view;
  const placed = useMemo(
    () =>
      items.flatMap((item) => {
        if (!map || w === 0) return [{ item, x: 0, y: 0, angle: 0, out: false }];
        const { x, y } = map.latLngToContainerPoint([item.lat, item.lon]);
        const out = x < 0 || y < 0 || x > w || y > h;
        if (!out) return [{ item, x, y, angle: 0, out }];
        return item.beyond ? [{ item, ...atEdge([x, y], w, h, 1.4 * em), out }] : [];
      }),
    // `view` tells that the map has moved
    [map, items, w, h, em, view], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const { cards, names } = useMemo(() => {
    const rects = placed.map(({ item, x, y, out }) => {
      const r = (out ? 1 : (item.half ?? 0.5)) * em;
      return { x: x - r, y: y - r, w: 2 * r, h: 2 * r, soft: item.soft === true && !out };
    });
    const marks: Rect[] = rects.filter((m) => !m.soft);
    const wants = placed.flatMap(({ item, x, y, out }) => {
      const size = sizes[item.key];
      return item.card && size && size[0] > 0 ? [{ key: item.key, x, y, r: (out ? 1 : (item.half ?? 0.5)) * em, w: size[0], h: size[1] }] : [];
    });
    const cards = spread(wants, w, h, marks);
    const middles = org.neighbours.flatMap((n) => {
      const at = centreOf(n.geometry);
      if (!map || !at || w === 0) return [];
      const { x, y } = map.latLngToContainerPoint([at[1], at[0]]);
      return [{ text: n.name, x, y, size: 1.05 * em }];
    });
    return { cards, names: placeNames(middles, w, h, [...cards.values(), ...marks]) };
  }, [placed, sizes, w, h, em, map, org]);

  return (
    <div className={css.area}>
      <LeafletMap base={base.data} dots={NONE} cells={NONE} cellDeg={0.05} selected={null} basemap="terrain" dark={theme === 'dark'} onPick={nothing} onMap={setMap} label={label} focus={focus} />
      <div ref={over} className={css.over} data-moving={moving || undefined}>
        <svg className={css.names} width={w} height={h} aria-hidden="true">
          {names.map((n) => (
            <text key={n.text} x={n.x} y={n.y} fontSize={n.size}>
              {n.text}
            </text>
          ))}
          {placed.map(({ item, x, y }) => {
            const c = cards.get(item.key);
            if (!c) return null;
            const [tx, ty] = [Math.max(c.x, Math.min(x, c.x + c.w)), Math.max(c.y, Math.min(y, c.y + c.h))];
            return <line key={item.key} className={css.lead} x1={x} y1={y} x2={tx} y2={ty} />;
          })}
        </svg>
        <ul className={css.items} aria-label={label}>
          {/* the last drawn lies on top */}
          {[...placed].reverse().map(({ item, x, y, angle, out }) => {
            const c = cards.get(item.key);
            return (
              <li key={item.key}>
                <span className={css.mark} style={{ left: x, top: y, transform: `translate(-50%, -50%) rotate(${out ? angle : 0}deg)` }}>
                  {out ? item.beyond : item.mark}
                </span>
                {item.card && (
                  <span data-card={item.key} className={css.card} data-off={c ? undefined : true} style={c ? { left: c.x, top: c.y } : undefined}>
                    {item.card}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  ); // prettier-ignore
}
