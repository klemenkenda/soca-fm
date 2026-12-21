import { useMemo } from 'react';

import { useOfficialWarnings } from '../../api/queries';
import { useNow } from '../../hooks';
import { officialOf, type Official } from '../board/official';

/** One warning for one time, with all the areas it is given for: a line of a list. Those in force come first, then
 * the more severe, then the sooner. */
export function gather(items: Official[]): Official[][] {
  const by = new Map<string, Official[]>();
  for (const o of items) {
    const key = [o.hazard, o.severity, o.start, o.end, o.attrs.text_sl ?? o.attrs.text_en].join('|');
    by.set(key, [...(by.get(key) ?? []), o]);
  }
  const groups = [...by.values()]; // the items come in the order of their weight, and so do the groups
  return [...groups.filter(([o]) => !o!.announced), ...groups.filter(([o]) => o!.announced)];
}

/** The official warnings of ARSO in force or announced: each with its area, and gathered for a list. */
export function useOfficial() {
  const now = useNow();
  // by the quarter of an hour, as on the board: the same question, the same answer in the cache
  const query = useOfficialWarnings(new Date(Math.floor(now / 900_000) * 900_000).toISOString());
  const items = useMemo(() => officialOf(query.data, now), [query.data, now]);
  const groups = useMemo(() => gather(items), [items]);
  return { query, items, groups };
}
