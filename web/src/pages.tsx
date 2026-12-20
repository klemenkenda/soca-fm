// The pages of the application: one table gives the routes and the navigation.
// Dashboards will be added to it from GET /dashboards once the API has that endpoint.
import type { ReactNode } from 'react';

import type { Role } from './api/queries';
import { Situation } from './pages/Situation';

export interface Page {
  /** Path under the application's address; '' is the first page. */
  path: string;
  /** Key of the name in the locale files. */
  label: string;
  /** The least role that may open it; without one it is public. */
  least?: Role;
  element: ReactNode;
}

export const PAGES: Page[] = [{ path: '', label: 'nav.situation', element: <Situation /> }];
