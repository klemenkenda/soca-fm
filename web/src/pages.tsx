// The pages of the application: one table gives the routes and the navigation.
// Dashboards will be added to it from GET /dashboards once the API has that endpoint.
import type { ReactNode } from 'react';

import type { Role } from './api/queries';
import { Catalogue } from './pages/Catalogue';
import { EntityPage } from './pages/EntityPage';
import { OpsJobs } from './pages/ops/Jobs';
import { OpsLive } from './pages/ops/Live';
import { OpsLoader } from './pages/ops/Loader';
import { OpsOverview } from './pages/ops/Overview';
import { OpsProcesses } from './pages/ops/Processes';
import { SeriesPage } from './pages/SeriesPage';
import { Situation } from './pages/Situation';
import { Source } from './pages/Source';

export interface Page {
  /** Path under the application's address; '' is the first page. */
  path: string;
  /** Key of the name in the locale files. A page without one is reached from another, not from the navigation. */
  label?: string;
  /** The least role that may open it; without one it is public. */
  least?: Role;
  /** The icon beside the name in the navigation (`shell/icons.tsx`). */
  icon?: string;
  element: ReactNode;
}

export const PAGES: Page[] = [
  { path: '', label: 'nav.situation', icon: 'situation', element: <Situation /> },
  { path: 'catalogue', label: 'nav.catalogue', icon: 'catalogue', element: <Catalogue /> },
  { path: 'catalogue/sources/:name', element: <Source /> },
  { path: 'series/:id', element: <SeriesPage /> },
  { path: 'entities/:id', element: <EntityPage /> },
  { path: 'ops', label: 'nav.ops', least: 'operator', icon: 'ops', element: <OpsOverview /> },
  { path: 'ops/live', least: 'operator', element: <OpsLive /> },
  { path: 'ops/processes', least: 'operator', element: <OpsProcesses /> },
  { path: 'ops/jobs', least: 'operator', element: <OpsJobs /> },
  { path: 'ops/loader', least: 'operator', element: <OpsLoader /> },
];
