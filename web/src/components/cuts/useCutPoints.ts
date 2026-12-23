import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { lineOf, tell } from '../../eventLine';
import { formatNumber } from '../../format';
import { useReader } from '../events/EventPhases';
import type { Cut } from './cuts';
import type { CutPoint, CutWords } from './useCutLayer';

/** The cuts as a map draws them, each with its line, and the words around them. */
export function useCutPoints(cuts: Cut[]): { points: CutPoint[]; words: CutWords } {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { nameOf, municipality, now } = useReader();
  const minute = Math.floor(now / 60_000) * 60_000;
  const points = useMemo(
    () =>
      cuts.map(({ e, state, lon, lat, near }) => ({
        id: e.event_id,
        state,
        lon,
        lat,
        near,
        line: lineOf(tell(e, { t, lang, now: minute, nameOf, municipality })),
      })),
    // `municipality` is made anew each time and follows the map base, which the names of the types come after
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [cuts, minute, t, lang, nameOf],
  );
  const words = useMemo(
    () => ({
      now: (n: number) => t('cuts.now', { n: formatNumber(n, lang) }),
      announced: (n: number) => t('cuts.coming', { n: formatNumber(n, lang) }),
      near: t('cuts.near'),
    }),
    [t, lang],
  );
  return { points, words };
}
