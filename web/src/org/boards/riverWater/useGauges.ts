// The river gauges with all that is measured there.
import { useQueries } from '@tanstack/react-query';

import { entityQuery } from './data';

/** `isPending`: some are still to come, so which is nearest is not known yet. */
export function useGauges(ids: number[]) {
  return useQueries({
    queries: ids.map((id) => entityQuery(id)),
    combine: (all) => ({ list: all.flatMap((x) => (x.data ? [x.data] : [])), isPending: all.some((x) => x.isPending) }),
  });
}
