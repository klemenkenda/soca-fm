// The dashboards made for portals. A new one is a folder here, a line below and its name in `BOARDS` of
// `soca_fm/auth/orgs.py`; a portal shows those that its definition names, in that order.
import type { Board } from './board';

export const BOARDS: Board[] = [];

/** Those of a portal; a name that this version does not know is passed over. */
export const boardsOf = (names: string[]): Board[] => names.flatMap((name) => BOARDS.filter((b) => b.name === name));
