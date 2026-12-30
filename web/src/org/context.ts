// What every page of an organisation's portal is given (`/org/:slug`): whose it is, and where it lies.
import { createContext, useContext } from 'react';

import type { Schemas } from '../api/client';
import { inside } from '../components/overview/geo';

export type Geometry = { [key: string]: unknown };
/** West, south, east, north, in degrees. */
export type Box = [number, number, number, number];
export interface Area {
  entity_id: number;
  name: string;
  geometry: Geometry;
}
export interface Org {
  slug: string;
  name: string;
  /** A picture on this site; most have none. */
  emblem: { url: string; alt: string } | null;
  municipality: Area;
  neighbours: Area[];
  /** The entity ids of all of them, its own first: what a page asks the API for. */
  ids: number[];
  /** The municipality alone. */
  box: Box;
  /** With its neighbours. */
  around: Box;
  /** The parts that it has, as the API names them. */
  modules: string[];
  /** The dashboards chosen for it, in their order. */
  dashboards: string[];
  /** Those made for portals that it has, in their order (`boards/index.ts`). */
  boards: string[];
  /** Who distributes electricity in them, and whether its power cuts are here (`useCutsGap`); null for who may not see cuts. */
  distributors?: Schemas['OrgDistributor'][] | null;
  /** All of it, when this is the municipality alone: for what a reader always needs from beside it. */
  whole?: Org;
}

export const OrgContext = createContext<Org | null>(null);

/** Whether the neighbours are added, for the switch in the heading; null where there are none. */
export const ReachContext = createContext<{ wide: boolean; setWide: (wide: boolean) => void } | null>(null);

/** Of an organisation, the municipality alone: what a page shows until somebody adds the neighbours. */
export const alone = (org: Org): Org => ({ ...org, neighbours: [], ids: [org.municipality.entity_id], around: org.box, whole: org });

/** The organisation whose portal this is. Only inside its frame, which draws a page when all of this is known. */
export function useOrg(): Org {
  const org = useContext(OrgContext);
  if (!org) throw new Error('useOrg outside the frame of an organisation');
  return org;
}

interface Placed {
  lon?: number | null;
  lat?: number | null;
}

/** The area of the organisation that something lies in: the municipality before a neighbour, null when outside. */
export function areaAt(org: Org, at: Placed): Area | null {
  if (at.lon == null || at.lat == null) return null;
  return [org.municipality, ...org.neighbours].find((a) => inside(a.geometry, at.lon!, at.lat!)) ?? null;
}

/** The neighbour that a place lies in, to be said beside its name; null for the municipality's own, and where the name says it. */
export const besideOf = (org: Org, area: Area, name: string): string | null =>
  area === org.municipality || `${name.replace(',', ' ')} `.startsWith(`${area.name} `) ? null : area.name;

/** What lies in the municipality or beside it: its own first, each with its area; the order is else kept. */
export function nearby<T extends Placed>(org: Org, items: T[]): { item: T; area: Area }[] {
  const all = items.flatMap((item) => {
    const area = areaAt(org, item);
    return area ? [{ item, area }] : [];
  });
  return [...all.filter((x) => x.area === org.municipality), ...all.filter((x) => x.area !== org.municipality)];
}
