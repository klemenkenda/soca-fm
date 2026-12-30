// The river gauges with all that is measured there.
import { useQueries } from '@tanstack/react-query';

import { entityQuery } from './data';

export function useGauges(ids: number[]) {
  return useQueries({ queries: ids.map((id) => entityQuery(id)), combine: (all) => all.flatMap((x) => (x.data ? [x.data] : [])) });
}
