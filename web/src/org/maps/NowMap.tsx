// The normal map of the site on the first page: opened on the municipality, with its sensors, warnings and layers, and on
// it what happened there in the last days. Power cuts and the weather on the roads the map has by itself.
import '../words';

import L from 'leaflet';
import { useEffect, useMemo, useState } from 'react';

import type { EventItem } from '../../api/queries';
import { useReader } from '../../components/events/EventPhases';
import { lineOf, tell } from '../../eventLine';
import { MapPage } from '../../pages/MapPage';
import { useOrg } from '../context';
import { placeOf, signOf } from '../signs';
import { useFocus } from './focusOf';
import css from './maps.module.css';

/** What has marks of its own on the map, or none because it is of a region. */
const OWN = /^(power_cut|grid_outage|weather_condition|warning_|official_warning|threshold_exceedance)/;
const SIZE = 20;

/** `pointed`: an event of the list, shown for as long as it is pointed at; `opened`: its words stay until they are closed. */
export function NowMap({ events, pointed, opened }: { events: EventItem[]; pointed: EventItem | null; opened: { e: EventItem } | null }) {
  const focus = useFocus();
  const [map, setMap] = useState<L.Map | null>(null);
  useEventMarks(map, events, pointed, opened);
  return <MapPage key={`${focus.key}-${focus.around.length}`} focus={focus} brief onMap={setMap} />;
}

/** A small disc for each event, in the colour of its kind and with its sign; the sensors lie above them. */
function useEventMarks(map: L.Map | null, events: EventItem[], pointed: EventItem | null, opened: { e: EventItem } | null) {
  const org = useOrg();
  const reader = useReader();
  const marks = useMemo(
    () =>
      events.flatMap((e) => {
        const at = OWN.test(e.type) ? null : placeOf(org, e);
        return at ? [{ at, ...signOf(e), tip: lineOf(tell(e, reader)) }] : [];
      }),
    // `reader` is made anew with every look at the clock; its words follow the language and the names of the types
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [events, org, reader.lang, reader.nameOf],
  );
  useEffect(() => {
    if (!map) return;
    const pane = map.getPane('events') ?? map.createPane('events');
    pane.style.zIndex = '407'; // under the places (410)
    // those of one place one mark, the newest with its sign, and a line of words each
    const by = new Map<string, typeof marks>();
    for (const m of marks) by.set(m.at.join(), [...(by.get(m.at.join()) ?? []), m]);
    const group = L.layerGroup(
      [...by.values()].map((list) => {
        const { at, colour, d } = list[0]!;
        const words = document.createElement('div');
        for (const { tip } of list) words.appendChild(document.createElement('div')).textContent = tip;
        const count = list.length > 1 ? `<b>${list.length}</b>` : ''; // nothing from the data becomes markup but this number
        const html = `<span class="${css.event}" style="background:${colour}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>${count}</span>`;
        return L.marker([at[1], at[0]], { icon: L.divIcon({ html, className: '', iconSize: [SIZE, SIZE] }), pane: 'events', keyboard: false }).bindTooltip(words);
      }),
    ).addTo(map);
    return () => {
      group.remove();
    };
  }, [map, marks]);

  useEffect(() => {
    const at = pointed && placeOf(org, pointed);
    if (!map || !at) return;
    const icon = L.divIcon({ html: `<span class="${css.pointed}"></span>`, className: '', iconSize: [40, 40] });
    const ring = L.marker([at[1], at[0]], { icon, pane: 'alerts', interactive: false, keyboard: false }).addTo(map);
    return () => {
      ring.remove();
    };
  }, [map, pointed, org]);

  useEffect(() => {
    const at = opened && placeOf(org, opened.e);
    if (!map || !at) return;
    const words = document.createElement('div');
    words.textContent = lineOf(tell(opened.e, reader));
    const popup = L.popup({ maxWidth: 280 }).setLatLng([at[1], at[0]]).setContent(words).openOn(map);
    return () => {
      popup.remove();
    };
    // opened by a click, not by the clock that `reader` follows
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, opened, org]);
}
