import type { Assessment } from '../../api/assist';

/** As many alerts as one question may be about. */
export const MOST_ALERTS = 1000;

/** The newest answer about a line of alerts, led by the first of `ids`. The server does not know our lines, so whether
 * the line has grown since is seen here. */
export function answerOf(ids: number[], newestFirst: Assessment[]): Assessment | undefined {
  const a = newestFirst.find((x) => x.about === 'alert' && x.alert_ids?.includes(ids[0]!));
  if (!a) return undefined;
  const asked = new Set(a.alert_ids);
  return ids.slice(0, MOST_ALERTS).some((id) => !asked.has(id)) ? { ...a, outdated: true } : a;
}
