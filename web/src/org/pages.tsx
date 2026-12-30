// The pages of an organisation's portal: one table gives the paths and the navigation, as `pages.tsx` for the whole.
import { lazy, type ComponentType } from 'react';

import { OrgOverview } from './Overview';

const OrgForecasts = lazy(() => import('./Forecasts').then((m) => ({ default: m.OrgForecasts })));
const OrgDashboards = lazy(() => import('./Dashboards').then((m) => ({ default: m.OrgDashboards })));

export interface OrgPage {
  /** Under `/org/:slug/`; '' is the first page. */
  path: string;
  /** Its name among the modules of the API's answer: an organisation has those it lists, in that order. */
  module?: string;
  /** Key of the name in the locale files. */
  label: string;
  Page: ComponentType;
}

/** A new page is a line here. The first has no module: everybody has it. */
export const ORG_PAGES: OrgPage[] = [
  { path: '', label: 'org.nav.overview', Page: OrgOverview },
  { path: 'forecasts', module: 'forecasts', label: 'org.nav.forecasts', Page: OrgForecasts },
  { path: 'dashboards', module: 'dashboards', label: 'org.nav.dashboards', Page: OrgDashboards },
];
