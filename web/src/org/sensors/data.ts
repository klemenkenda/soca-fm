// The answer about the measuring places of a municipality; which of them work is decided on the server.
import type { State as Mark } from '../../api/queries';
import { AT_CORNERS, kindOf, type Kind } from '../area/data';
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

export type What = Kind | (typeof AT_CORNERS)[string];
/** What a place measures, also when it sends nothing now. */
export const whatOf = (station: Station): What =>
  AT_CORNERS[station.type] ?? kindOf({ kind: station.kind, series: station.series.map((s) => ({ ...s, state: 'works' })) });

const plain = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
/** Whether every word that is looked for stands in one of the texts; č is found by c as well. */
export function says(words: string, texts: (string | null | undefined)[]): boolean {
  const all = plain(texts.join(' '));
  return plain(words).split(/\s+/).every((w) => all.includes(w));
}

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
