import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { usePowerCuts, useSources, type Within } from '../../api/queries';
import { useNow } from '../../hooks';
import { cutsOf, standing, stateOf } from './cuts';

/** The cuts of now and those announced. Without access to their source nothing is asked, and `may` is false: a page
 * then shows nothing of them, not even that it shows none. `celje`: the cuts of Elektro Celje are among them, which only
 * an admin gets (D-202); the others read, as ever, that they are missing. */
export function useCuts({ on = true, centres, municipality }: { on?: boolean; centres?: Map<number, [number, number] | null>; municipality?: Within } = {}) {
  const { i18n } = useTranslation();
  const sources = useSources(i18n.language);
  const listed = sources.data?.items.some((s) => s.name === 'power_cuts') ?? false;
  const celje = listed && (sources.data?.items.some((s) => s.name === 'celje_cuts') ?? false);
  // in an area of one's own the answer tells: without a cut in it nothing is said, for it may be that one sees none
  const asked = listed || municipality !== undefined;
  const query = usePowerCuts(on && asked, municipality);
  const may = listed || (municipality !== undefined && (query.data?.length ?? 0) > 0);
  const now = Math.floor(useNow() / 60_000) * 60_000;
  const data = may ? query.data : undefined;
  /** all of them, also those that no place is known of */
  const items = useMemo(() => standing(data ?? [], now).map((e) => ({ e, state: stateOf(e, now) })), [data, now]);
  const cuts = useMemo(() => cutsOf(data ?? [], now, centres), [data, now, centres]);
  return { may, celje, known: data !== undefined, cuts, items, now, failed: asked && query.isError, pending: sources.isPending || (asked && on && query.isPending) };
}
