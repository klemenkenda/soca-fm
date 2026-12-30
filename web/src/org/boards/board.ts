// What a dashboard that is made for a portal consists of. It asks for the municipality by its number and never by its
// name, so that the next portal can have it too.
import type { ComponentType, ReactNode } from 'react';

import type { Credits } from '../../components/Attribution';

/** How it is now, in a sentence: on the card of the dashboard, and at the head of its page. */
export interface Now {
  /** `none`: there are no such data in the municipality. Then there is no card, and the page says so. */
  state: 'loading' | 'none' | 'failed' | 'ok';
  text?: ReactNode;
  tone?: 'ok' | 'warning' | 'critical';
  /** The time that the sentence is about. */
  at?: string;
  credits?: Credits;
}

export interface Board {
  /** Its name in addresses and in the definition of a portal (`BOARDS` in `soca_fm/auth/orgs.py`). */
  name: string;
  /** Key of its title. */
  label: string;
  icon: string;
  /** Asked for on the page of cards as well, for every dashboard there: only what is quick. */
  useNow: () => Now;
  /** What stands below the heading and the sentence, which the frame draws. */
  Page: ComponentType;
}
