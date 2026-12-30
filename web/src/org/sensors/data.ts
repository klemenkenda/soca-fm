// The answer about the measuring places of a municipality; which of them work is decided on the server.
import type { State as Mark } from '../../api/queries';
import type { OrgSensors, OrgSeries, OrgStation, SensorState } from '../api';

export type Sensors = OrgSensors;
export type Station = OrgStation;
export type Measurement = OrgSeries;
export type State = SensorState;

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

/** A publisher in a few words, as our records name some with an explanation in English: "Agency (AGE, English Name); by a
 * portal" is "Agency (AGE)". The page of the licences has it in full. */
export const shortOwner = (publisher: string): string =>
  publisher
    .replace(/\s*\(([^)]*)\)/g, (_, inside: string) => {
      const first = inside.split(/[,;]/)[0]!.trim();
      return /^\p{Lu}{2,8}$/u.test(first) ? ` (${first})` : '';
    })
    .split(';')[0]!
    .trim() || publisher;

/** How many places somebody should look at. */
export const toLookAt = (totals: Sensors['totals']): number => totals.silent + totals.late + totals.partly;
