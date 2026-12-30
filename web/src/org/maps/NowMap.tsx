// The normal map of the site on the first page: opened on the municipality, with its sensors, warnings and layers, and on
// it what happened there in the last seven days. Power cuts and the weather on the roads the map has by itself.
import '../words';

import L from 'leaflet';
import { useEffect, useMemo, useState } from 'react';

import { useEventsBetween } from '../../api/queries';
import { eventColour, quakeColour } from '../../colours';
import { centreOf, GLYPHS, kindOf, SHOWN_TYPES } from '../../components/board/marks';
import { useReader } from '../../components/events/EventPhases';
import { lineOf, tell } from '../../eventLine';
import { useNow } from '../../hooks';
import { inWeek } from '../../important';
import { MapPage } from '../../pages/MapPage';
import { areaAt, useOrg, type Org } from '../context';
import { useFocus } from './focusOf';
import css from './maps.module.css';

const HOUR = 3_600_000;
const DAYS = 7;

export function NowMap() {
  const focus = useFocus();
  const [map, setMap] = useState<L.Map | null>(null);
  useEventMarks(map);
  return <MapPage key={`${focus.key}-${focus.around.length}`} focus={focus} brief onMap={setMap} />;
}

/** One of which only the municipality is known stands in the middle of it. */
function placeOf(org: Org, { lon, lat, entity_id }: { lon?: number | null; lat?: number | null; entity_id?: number | null }): [number, number] | null {
  if (lon != null && lat != null) return areaAt(org, { lon, lat }) ? [lon, lat] : null;
  const area = [org.municipality, ...org.neighbours].find((a) => a.entity_id === entity_id);
  return area ? centreOf(area.geometry) : null;
}

/** A disc for each event, in the colour of its kind and with its sign. */
function useEventMarks(map: L.Map | null) {
  const org = useOrg();
  const reader = useReader();
  const hour = Math.floor(useNow() / HOUR) * HOUR;
  const groups = useMemo(() => [{ types: SHOWN_TYPES }], []);
  const { items } = useEventsBetween(groups, new Date(hour - DAYS * 24 * HOUR).toISOString(), new Date(hour + HOUR).toISOString(), org.ids);
  const marks = useMemo(
    () =>
      inWeek(items).flatMap((e) => {
        const at = placeOf(org, e);
        const kind = kindOf(e);
        if (!at || (!kind && e.type !== 'earthquake')) return [];
        const colour = e.type === 'earthquake' ? quakeColour(e.magnitude) : eventColour(kind!);
        return [{ at, colour, glyph: GLYPHS[kind ?? 'quake'], tip: lineOf(tell(e, reader)) }];
      }),
    // `reader` is made anew every second; its words follow the language and the names of the types
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [items, org, reader.lang, reader.nameOf],
  );
  useEffect(() => {
    if (!map) return;
    // the newest on top, and those of one place one line of words each
    const by = new Map<string, typeof marks>();
    for (const m of marks) by.set(m.at.join(), [...(by.get(m.at.join()) ?? []), m]);
    const group = L.layerGroup(
      [...by.values()].map((list) => {
        const { at, colour, glyph } = list[0]!;
        const words = document.createElement('div');
        for (const { tip } of list) words.appendChild(document.createElement('div')).textContent = tip;
        const count = list.length > 1 ? `<b>${list.length}</b>` : ''; // nothing from the data becomes markup but this number
        const html = `<span class="${css.event}" style="background:${colour}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${glyph}"/></svg>${count}</span>`;
        return L.marker([at[1], at[0]], { icon: L.divIcon({ html, className: '', iconSize: [28, 28] }), pane: 'alerts', keyboard: false }).bindTooltip(words);
      }),
    ).addTo(map);
    return () => {
      group.remove();
    };
  }, [map, marks]);
}
