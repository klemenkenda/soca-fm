import { useMemo } from 'react';

import { useBoardEvents, type Within } from '../../api/queries';
import { useNow } from '../../hooks';
import { kindOf, SHOWN_TYPES } from './marks';

const HOUR = 3_600_000;

/** The incidents of the last 24 hours that the reader may see, as the board, the alerts page and the menu count them. */
export function useIncidents(municipality?: Within) {
  const now = useNow();
  // by the quarter of an hour: the question stays the same for a while, and so does its answer in the cache
  const since = new Date(Math.floor((now - 24 * HOUR) / (HOUR / 4)) * (HOUR / 4)).toISOString();
  const events = useBoardEvents(SHOWN_TYPES, since, municipality);
  const items = useMemo(
    () =>
      (events.data?.items ?? []).flatMap((e) => {
        const kind = kindOf(e);
        return kind ? [{ e, kind }] : [];
      }),
    [events.data],
  );
  return { events, items };
}
