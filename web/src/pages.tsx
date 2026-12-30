// The pages of the application: one table gives the routes and the navigation.
import { lazy, Suspense, type ReactNode } from 'react';

import type { Role } from './api/queries';
import { Moved } from './components/Moved';
import { Loading } from './components/states';
import { AccountPage } from './pages/AccountPage';
import { AlertsPage } from './pages/AlertsPage';
import { Board } from './pages/Board';
import { Catalogue } from './pages/Catalogue';
import { DashboardsPage } from './pages/DashboardsPage';
import { EntityPage } from './pages/EntityPage';
import { ForecastsPage } from './pages/ForecastsPage';
import { Home } from './pages/Home';
import { Licences } from './pages/Licences';
import { ModelPage } from './pages/ModelPage';
import { OpsJobs } from './pages/ops/Jobs';
import { OpsHistory } from './pages/ops/History';
import { OpsLive } from './pages/ops/Live';
import { OpsFlow } from './pages/ops/Flow';
import { OpsLoader } from './pages/ops/Loader';
import { OpsOverview } from './pages/ops/Overview';
import { OpsProcesses } from './pages/ops/Processes';
import { SeriesPage } from './pages/SeriesPage';
import { Source } from './pages/Source';
import { SituationPage } from './pages/SituationPage';
import { StatusPage } from './pages/StatusPage';

// the map brings Leaflet along: it is fetched when the page is opened, not with every page
const MapPage = lazy(() => import('./pages/MapPage').then((m) => ({ default: m.MapPage })));

const EntityMapPage = lazy(() => import('./pages/EntityMapPage').then((m) => ({ default: m.EntityMapPage })));

const OpsMissingPage = lazy(() => import('./pages/ops/Missing').then((m) => ({ default: m.OpsMissingPage })));

// only an admin opens it
const PeoplePage = lazy(() => import('./pages/PeoplePage').then((m) => ({ default: m.PeoplePage })));

// scenarios are for those who are logged in
const ScenariosPage = lazy(() => import('./pages/ScenariosPage').then((m) => ({ default: m.ScenariosPage })));
const ScenarioNewPage = lazy(() => import('./pages/ScenarioNewPage').then((m) => ({ default: m.ScenarioNewPage })));
const RoadBreaksPage = lazy(() => import('./pages/RoadBreaksPage').then((m) => ({ default: m.RoadBreaksPage })));
const ScenarioPage = lazy(() => import('./pages/ScenarioPage').then((m) => ({ default: m.ScenarioPage })));
const ScenarioComparePage = lazy(() =>
  import('./pages/ScenarioComparePage').then((m) => ({ default: m.ScenarioComparePage })),
);

// the portal of an organisation is for its members
const OrgPortal = lazy(() => import('./org/OrgPortal').then((m) => ({ default: m.OrgPortal })));

// the dashboards bring their widgets and the editor along
const DashboardPage = lazy(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));

export interface Page {
  /** Path under the application's address; '' is the first page. */
  path: string;
  /** Key of the name in the locale files. A page without one is reached from another, not from the navigation. */
  label?: string;
  /** Key of the name on the browser's tab, where there is no label. A page without either names itself (`TabName`). */
  tab?: string;
  /** The least role that may open it; without one it is public. */
  least?: Role;
  /** The icon beside the name in the navigation (`shell/icons.tsx`). */
  icon?: string;
  /** The page fills the screen by itself: no menu, no frame. */
  bare?: boolean;
  element: ReactNode;
}

export const PAGES: Page[] = [
  { path: '', label: 'nav.situation', icon: 'situation', element: <Home /> },
  { path: 'now', element: <Moved to="/" /> },
  {
    path: 'map',
    label: 'nav.map',
    icon: 'map',
    element: (
      <Suspense fallback={<Loading />}>
        <MapPage />
      </Suspense>
    ),
  },
  {
    path: 'objects',
    label: 'nav.entityMap',
    icon: 'objects',
    element: (
      <Suspense fallback={<Loading />}>
        <EntityMapPage />
      </Suspense>
    ),
  },
  { path: 'forecasts', label: 'nav.forecasts', icon: 'forecast', element: <ForecastsPage /> },
  { path: 'forecasts/models/:name', element: <ModelPage /> },
  { path: 'alerts', label: 'nav.alerts', icon: 'alert', element: <AlertsPage /> },
  {
    path: 'scenarios',
    label: 'nav.scenarios',
    icon: 'scenario',
    least: 'viewer',
    element: (
      <Suspense fallback={<Loading />}>
        <ScenariosPage />
      </Suspense>
    ),
  },
  {
    path: 'scenarios/new',
    tab: 'scenario.new',
    least: 'viewer',
    element: (
      <Suspense fallback={<Loading />}>
        <ScenarioNewPage />
      </Suspense>
    ),
  },
  {
    path: 'scenarios/roads',
    tab: 'roadBreaks.title',
    least: 'viewer',
    element: (
      <Suspense fallback={<Loading />}>
        <RoadBreaksPage />
      </Suspense>
    ),
  },
  {
    path: 'scenarios/compare',
    tab: 'scenario.compareTitle',
    least: 'viewer',
    element: (
      <Suspense fallback={<Loading />}>
        <ScenarioComparePage />
      </Suspense>
    ),
  },
  {
    path: 'scenarios/:id',
    least: 'viewer',
    element: (
      <Suspense fallback={<Loading />}>
        <ScenarioPage />
      </Suspense>
    ),
  },
  { path: 'dashboards', label: 'nav.dashboards', icon: 'dashboards', element: <DashboardsPage /> },
  {
    path: 'dashboards/:slug',
    element: (
      <Suspense fallback={<Loading />}>
        <DashboardPage />
      </Suspense>
    ),
  },
  {
    path: 'org/:slug/*',
    bare: true, // it has a frame of its own, and asks for the login itself
    element: (
      <Suspense fallback={<Loading />}>
        <OrgPortal />
      </Suspense>
    ),
  },
  { path: 'board', label: 'nav.board', icon: 'board', bare: true, element: <Board /> },
  { path: 'situation', label: 'nav.live', icon: 'live', element: <SituationPage /> },
  { path: 'licences', tab: 'licences.title', element: <Licences /> },
  { path: 'catalogue', label: 'nav.catalogue', least: 'viewer', icon: 'catalogue', element: <Catalogue /> },
  { path: 'catalogue/sources/:name', least: 'viewer', element: <Source /> },
  { path: 'series/:id', element: <SeriesPage /> },
  { path: 'entities/:id', element: <EntityPage /> },
  // these two are reached from the person's menu (`shell/Shell.tsx`)
  { path: 'account', tab: 'account.title', least: 'viewer', element: <AccountPage /> },
  {
    path: 'people',
    tab: 'people.title',
    least: 'admin',
    element: (
      <Suspense fallback={<Loading />}>
        <PeoplePage />
      </Suspense>
    ),
  },
  { path: 'ops', label: 'nav.ops', least: 'operator', icon: 'ops', element: <StatusPage /> },
  { path: 'ops/machines', tab: 'nav.ops', least: 'operator', element: <OpsOverview /> },
  { path: 'ops/live', tab: 'nav.ops', least: 'operator', element: <OpsLive /> },
  { path: 'ops/history', tab: 'nav.ops', least: 'operator', element: <OpsHistory /> },
  {
    path: 'ops/missing',
    tab: 'nav.ops',
    least: 'operator',
    element: (
      <Suspense fallback={<Loading />}>
        <OpsMissingPage />
      </Suspense>
    ),
  },
  { path: 'ops/processes', tab: 'nav.ops', least: 'operator', element: <OpsProcesses /> },
  { path: 'ops/jobs', tab: 'nav.ops', least: 'operator', element: <OpsJobs /> },
  { path: 'ops/loader', tab: 'nav.ops', least: 'operator', element: <OpsLoader /> },
  { path: 'ops/data', tab: 'nav.ops', least: 'operator', element: <OpsFlow /> },
];
