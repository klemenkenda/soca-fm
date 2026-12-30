// The pages of an organisation's portal: one table gives the paths and the navigation, as `pages.tsx` for the whole.
import { lazy, type ComponentType } from 'react';

import { AccountPage } from '../pages/AccountPage';
import { OrgOverview } from './Overview';

const OrgSituation = lazy(() => import('./Situation').then((m) => ({ default: m.OrgSituation })));
const OrgWarnings = lazy(() => import('./Warnings').then((m) => ({ default: m.OrgWarnings })));
const OrgForecasts = lazy(() => import('./Forecasts').then((m) => ({ default: m.OrgForecasts })));
const OrgDashboards = lazy(() => import('./Dashboards').then((m) => ({ default: m.OrgDashboards })));
const BoardPage = lazy(() => import('./boards/BoardPage').then((m) => ({ default: m.BoardPage })));
const OrgEvents = lazy(() => import('./events/Events').then((m) => ({ default: m.OrgEvents })));
const OrgEvent = lazy(() => import('./events/OneEvent').then((m) => ({ default: m.OrgEvent })));
const Sensors = lazy(() => import('./sensors/Sensors').then((m) => ({ default: m.Sensors })));
const OrgLicences = lazy(() => import('./Licences').then((m) => ({ default: m.OrgLicences })));
const OrgMap = lazy(() => import('./maps/OrgMap').then((m) => ({ default: m.OrgMap })));
const OrgEntity = lazy(() => import('./Things').then((m) => ({ default: m.OrgEntity })));
const OrgSeries = lazy(() => import('./Things').then((m) => ({ default: m.OrgSeries })));
const OrgObjects = lazy(() => import('./maps/OrgObjects').then((m) => ({ default: m.OrgObjects })));
const OrgWhatIf = lazy(() => import('./WhatIf').then((m) => ({ default: m.OrgWhatIf })));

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
  /** The icon in the menu (`shell/icons.tsx`). */
  icon?: string;
  /** Shows the municipality alone, until the reader adds the neighbours with the switch of the frame. The page needs to
   * do nothing for it: `useOrg` gives it no neighbours. */
  reach?: boolean;
  /** Every portal has it, and it stands before the modules, not after them. */
  early?: boolean;
  /** Fills the window: no menu and no heading, only its own way back. */
  bare?: boolean;
  Page: ComponentType;
}

/** A new page is a line here. Those without a module every portal has: the first page and the `early` ones before the modules, the rest after. */
export const ORG_PAGES: OrgPage[] = [
  { path: '', label: 'org.nav.overview', icon: 'org', reach: true, early: true, Page: OrgOverview },
  { path: 'alerts', label: 'org.nav.warnings', icon: 'alert', reach: true, early: true, Page: OrgWarnings },
  { path: 'events', label: 'org.nav.events', icon: 'live', reach: true, early: true, Page: OrgEvents },
  { path: 'situation', module: 'situation', label: 'org.nav.situation', icon: 'board', bare: true, Page: OrgSituation },
  { path: 'forecasts', module: 'forecasts', label: 'org.nav.forecasts', icon: 'forecast', reach: true, Page: OrgForecasts },
  { path: 'dashboards', module: 'dashboards', label: 'org.nav.dashboards', icon: 'dashboards', Page: OrgDashboards },
  { path: 'dashboards/:slug', module: 'dashboards', reach: true, Page: BoardPage },
  { path: 'sensors', module: 'sensors', label: 'org.nav.sensors', icon: 'status', Page: Sensors },
  { path: 'map', module: 'map', label: 'org.nav.map', icon: 'map', Page: OrgMap },
  { path: 'objects', module: 'objects', label: 'org.nav.objects', icon: 'objects', Page: OrgObjects },
  { path: 'what-if', module: 'scenarios', label: 'org.nav.whatIf', icon: 'scenario', Page: OrgWhatIf },
  { path: 'entities/:id', Page: OrgEntity },
  { path: 'series/:id', Page: OrgSeries },
  { path: 'events/:id', Page: OrgEvent },
  { path: 'licences', label: 'licences.title', icon: 'catalogue', Page: OrgLicences },
  { path: 'account', tab: 'account.title', Page: AccountPage },
];
