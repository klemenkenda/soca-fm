// The dashboards made for portals. A new one is a folder here, a line below and its name in `BOARDS` of
// `soca_fm/auth/orgs.py`; a portal shows those that its definition names, in that order.
import { lazy } from 'react';

import { useNow as useAirNoise } from './air-noise/useNow';
import type { Board } from './board';
import { useNow as useCityTraffic } from './city-traffic/useNow';
import { useNow as useCityWater } from './city-water/useNow';
import { useNow as useFloods } from './floods/useNow';
import { useNow as useRiverWater } from './riverWater/useNow';
import { useNow as useSafety } from './safety/useNow';
import { useNow as useTraffic } from './traffic/useNow';

export const BOARDS: Board[] = [
  { name: 'air-noise', label: 'airNoise.title', icon: 'air', useNow: useAirNoise, Page: lazy(() => import('./air-noise/AirAndNoise').then((m) => ({ default: m.AirAndNoise }))) },
  { name: 'traffic', label: 'orgTraffic.title', icon: 'road', useNow: useTraffic, Page: lazy(() => import('./traffic/Traffic').then((m) => ({ default: m.Traffic }))) },
  { name: 'safety', label: 'orgSafety.title', icon: 'shield', useNow: useSafety, Page: lazy(() => import('./safety/SafetyAndOutages').then((m) => ({ default: m.SafetyAndOutages }))) },
  { name: 'floods', label: 'floods.title', icon: 'river', useNow: useFloods, Page: lazy(() => import('./floods/Floods').then((m) => ({ default: m.Floods }))) },
  { name: 'river-water', label: 'riverWater.title', icon: 'river', useNow: useRiverWater, Page: lazy(() => import('./riverWater/RiverWater').then((m) => ({ default: m.RiverWater }))) },
  { name: 'city-traffic', label: 'cityTraffic.title', icon: 'road', useNow: useCityTraffic, Page: lazy(() => import('./city-traffic/CityTraffic').then((m) => ({ default: m.CityTraffic }))) },
  { name: 'city-water', label: 'cityWater.title', icon: 'river', useNow: useCityWater, Page: lazy(() => import('./city-water/CityWater').then((m) => ({ default: m.CityWater }))) },
]; // prettier-ignore

/** Those of a portal; a name that this version does not know is passed over. */
export const boardsOf = (names: string[]): Board[] => names.flatMap((name) => BOARDS.filter((b) => b.name === name));
