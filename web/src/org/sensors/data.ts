// The answer about the measuring places of a municipality; which of them work is decided on the server.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap } from '../../api/client';
import type { State as Mark } from '../../api/queries';

const ask = (slug: string, area: 'own' | 'around') =>
  unwrap(api.GET('/api/v1/org/{slug}/sensors', { params: { path: { slug }, query: { area } } }));

export type Sensors = Awaited<ReturnType<typeof ask>>;
export type Station = Sensors['stations'][number];
export type Measurement = Station['series'][number];
export type State = Station['state'];

export function useSensors(slug: string, area: 'own' | 'around', lang: string) {
  return useQuery({
    queryKey: ['org-sensors', slug, area, lang],
    queryFn: () => ask(slug, area),
    refetchInterval: 300_000,
  });
}

/** What needs a look comes first. */
export const STATES: State[] = ['silent', 'late', 'partly', 'works', 'off'];
/** The mark of each state is the one of the whole application; the word beside it tells late from partly. */
export const MARK: Record<State, Mark> = { silent: 'critical', late: 'warning', partly: 'warning', works: 'ok', off: 'off' };
export const COLOUR: Record<State, string> = {
  silent: 'var(--rose)',
  late: 'var(--state-warning)',
  partly: 'var(--state-warning)',
  works: 'var(--emerald)',
  off: 'var(--dim)',
};

export const inOrder = (stations: Station[], lang: string): Station[] =>
  [...stations].sort(
    (a, b) => STATES.indexOf(a.state) - STATES.indexOf(b.state) || a.name.localeCompare(b.name, lang, { numeric: true }),
  );

/** The measurements that should come and do not. */
export const lacking = (station: Station): Measurement[] =>
  station.series.filter((s) => s.state === 'silent' || s.state === 'late');

/** How many places somebody should look at. */
export const toLookAt = (totals: Sensors['totals']): number => totals.silent + totals.late + totals.partly;
