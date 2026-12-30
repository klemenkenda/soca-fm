// The dashboards made for portals. A new one is a folder here, a line below and its name in `BOARDS` of
// `soca_fm/auth/orgs.py`; a portal shows those that its definition names, in that order.
import { lazy } from 'react';

import type { Board } from './board';
import { useNow as useFloods } from './floods/useNow';
import { useNow as useRiverWater } from './riverWater/useNow';

export const BOARDS: Board[] = [
  { name: 'floods', label: 'floods.title', icon: 'river', useNow: useFloods, Page: lazy(() => import('./floods/Floods').then((m) => ({ default: m.Floods }))) },
  { name: 'river-water', label: 'riverWater.title', icon: 'river', useNow: useRiverWater, Page: lazy(() => import('./riverWater/RiverWater').then((m) => ({ default: m.RiverWater }))) },
]; // prettier-ignore

/** Those of a portal; a name that this version does not know is passed over. */
export const boardsOf = (names: string[]): Board[] => names.flatMap((name) => BOARDS.filter((b) => b.name === name));
