import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { useEventsNow, useSources, type EventItem, type Within } from '../../api/queries';
import { lineOf, roadWeather, tell } from '../../eventLine';
import { useReader } from '../events/EventPhases';
import type { RoadMark } from './glyphs';

export interface RoadPoint {
  id: number;
  e: EventItem;
  kind: RoadMark;
  lon: number;
  lat: number;
  /** what it is, as a line of its own (plain text) */
  line: string;
}

/** Dangerous weather on the roads now. Who may not see the operator's data is not even asked for them. */
export function useRoadWeather(on = true, municipality?: Within): { may: boolean; points: RoadPoint[]; failed: boolean } {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const sources = useSources(lang);
  // in an area of one's own the answer itself says what one may see of it
  const may = municipality !== undefined || (sources.data?.items.some((s) => s.name === 'nap') ?? false);
  const query = useEventsNow('weather_condition', on && may, municipality);
  const { nameOf, municipality: townOf, now } = useReader();
  const minute = Math.floor(now / 60_000) * 60_000;
  const items = may && on ? query.data?.items : undefined;
  const points = useMemo(
    () =>
      (items ?? []).flatMap((e): RoadPoint[] =>
        e.lon == null || e.lat == null
          ? []
          : [{ id: e.event_id, e, kind: roadWeather(e) ?? 'other', lon: e.lon, lat: e.lat, line: lineOf(tell(e, { t, lang, now: minute, nameOf, municipality: townOf })) }],
      ),
    // `townOf` is made anew each time and follows the map base, which the names of the types come after
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [items, minute, t, lang, nameOf],
  );
  return { may, points, failed: may && query.isError };
}
