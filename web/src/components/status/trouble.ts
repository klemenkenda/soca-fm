// What of the system needs attention: its components, the computing of forecasts and the live sources.
// Alerts on measured values are not in it: high water or a silent sensor is no fault of the system. The
// rules' alerts on sources are not added: they copy what the scheduler says, which is here already.
import type { State, Status } from '../../api/queries';

const ORDER: State[] = ['ok', 'off', 'unknown', 'warning', 'critical'];
export const worst = (states: State[]): State =>
  states.reduce<State>((a, b) => (ORDER.indexOf(b) > ORDER.indexOf(a) ? b : a), states[0] ?? 'unknown');
export const isBad = (state: State) => state === 'warning' || state === 'critical';

/** Used by the heading of the page Operations and by its number in the menu, so that they agree. */
export function troubleOf(status: Pick<Status, 'components' | 'forecasts' | 'feeds'>): { count: number; state: State } {
  const bad = [...status.components, ...status.forecasts, ...status.feeds].map((x) => x.state).filter(isBad);
  return { count: bad.length, state: bad.length > 0 ? worst(bad) : 'ok' };
}
