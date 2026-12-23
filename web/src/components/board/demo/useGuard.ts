// The live board comes before the demonstration: whatever a situation room must see at once ends it.
import { useEffect, useRef } from 'react';

import type { useLive } from '../live';

type Live = Pick<ReturnType<typeof useLive>, 'alerts' | 'official'>;

/** What stands on the live board that nobody may miss: radiation above a level, an alarm, a red warning of ARSO. */
export function grave(live: Live): { radiation: boolean; ids: string[] } {
  return {
    radiation: live.alerts.some((a) => a.urgent),
    ids: [
      ...live.alerts.filter((a) => a.alert.level === 'alarm').map((a) => `a${a.alert.alert_id}`),
      ...live.official.filter((o) => o.severity === 3).map((o) => `o${o.id}`),
    ],
  };
}

/** Calls `end` when radiation is raised, when an alarm or a red warning opens that was not there at the start, and when
 *  something is wrong with the board itself. */
export function useGuard(live: Live, problem: string | null, end: () => void) {
  const atStart = useRef<Set<string> | null>(null);
  const { radiation, ids } = grave(live);
  const now = ids.join();
  useEffect(() => {
    const listed = now ? now.split(',') : [];
    atStart.current ??= new Set(listed);
    if (radiation || problem || listed.some((id) => !atStart.current!.has(id))) end();
  }, [radiation, problem, now, end]);
}
