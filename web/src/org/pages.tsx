// The pages of an organisation's portal: one table gives the paths and the navigation, as `pages.tsx` for the whole.
import { lazy, type ComponentType } from 'react';

import { AccountPage } from '../pages/AccountPage';
import { Licences } from '../pages/Licences';
import { OrgOverview } from './Overview';

const OrgSituation = lazy(() => import('./Situation').then((m) => ({ default: m.OrgSituation })));
const OrgForecasts = lazy(() => import('./Forecasts').then((m) => ({ default: m.OrgForecasts })));
const OrgDashboards = lazy(() => import('./Dashboards').then((m) => ({ default: m.OrgDashboards })));
const DashboardPage = lazy(() => import('../pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));
const FloodsPage = lazy(() => import('./boards/floods/FloodsPage').then((m) => ({ default: m.FloodsPage })));
const Sensors = lazy(() => import('./sensors/Sensors').then((m) => ({ default: m.Sensors })));
const OrgMap = lazy(() => import('./maps/OrgMap').then((m) => ({ default: m.OrgMap })));
const OrgEntity = lazy(() => import('./Things').then((m) => ({ default: m.OrgEntity })));
const OrgSeries = lazy(() => import('./Things').then((m) => ({ default: m.OrgSeries })));
const OrgObjects = lazy(() => import('./maps/OrgObjects').then((m) => ({ default: m.OrgObjects })));

export interface OrgPage {
  /** Under `/org/:slug/`; '' is the first page. */
  path: string;
  /** Its name among the modules of the API's answer: an organisation has those it lists, in that order. */
  module?: string;
  /** Key of the name in the locale files. A page without one is reached from another, not from the menu, and has a
   * heading of its own. */
  label?: string;
  /** Key of the name on the browser's tab, where there is no label. A page without either names itself (`TabName`). */
  tab?: string;
  /** Has a heading of its own although it stands in the menu. */
  own?: boolean;
  /** The icon in the menu (`shell/icons.tsx`). */
  icon?: string;
  /** Shows the municipality alone, until the reader adds the neighbours with the switch of the frame. The page needs to
   * do nothing for it: `useOrg` gives it no neighbours. */
  reach?: boolean;
  /** Fills the window: no menu and no heading, only its own way back. */
  bare?: boolean;
  Page: ComponentType;
}

/** A new page is a line here. Those without a module every portal has: the first page before the modules, the rest after. */
export const ORG_PAGES: OrgPage[] = [
  { path: '', label: 'org.nav.overview', icon: 'org', reach: true, Page: OrgOverview },
  { path: 'situation', module: 'situation', label: 'org.nav.situation', icon: 'board', bare: true, Page: OrgSituation },
  { path: 'forecasts', module: 'forecasts', label: 'org.nav.forecasts', icon: 'forecast', reach: true, Page: OrgForecasts },
  { path: 'dashboards', module: 'dashboards', label: 'org.nav.dashboards', icon: 'dashboards', Page: OrgDashboards },
  { path: 'dashboards/floods', module: 'dashboards', Page: FloodsPage },
  { path: 'dashboards/:slug', module: 'dashboards', Page: DashboardPage },
  { path: 'sensors', module: 'sensors', label: 'org.nav.sensors', icon: 'status', Page: Sensors },
  { path: 'map', module: 'map', label: 'org.nav.map', icon: 'map', Page: OrgMap },
  { path: 'objects', module: 'objects', label: 'org.nav.objects', icon: 'objects', Page: OrgObjects },
  { path: 'entities/:id', Page: OrgEntity },
  { path: 'series/:id', Page: OrgSeries },
  { path: 'licences', label: 'licences.title', own: true, icon: 'catalogue', Page: Licences },
  { path: 'account', tab: 'account.title', Page: AccountPage },
];
