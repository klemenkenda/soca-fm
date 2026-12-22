// Which municipalities stand on the lists of risk. A risk is always there; the board shows it only where something
// going on makes it matter (D-128): ARSO's warning of what causes it, or a river that is or is expected to be high.
// How strong that is says how far the danger is taken to reach, and so how many people are counted.
import type { Alert, ExposureItem } from '../../api/queries';
import { START, type Degree } from '../exposure/choice';
import { within, type Risk } from './marks';
import type { Official, OfficialHazard, Severity } from './official';

export const RISKS: Risk[] = ['flood', 'landslide', 'wildfire'];
/** So many municipalities a risk, those with the most people. */
const EACH = 5;
/** Fewer people than this in a municipality is less than the estimate can tell. */
const LEAST = 50;
/** ARSO's warnings that make a risk matter, whether in force or announced. */
const CAUSES: Record<Risk, OfficialHazard[]> = {
  flood: ['flood', 'rain'],
  landslide: ['rain'],
  wildfire: ['fire'],
};
/** The extent that a yellow, an orange and a red warning stand for. This is our reading, not ARSO's. */
export const EXTENT: Record<Risk, Record<Severity, Degree>> = {
  flood: { 1: 'Q10', 2: 'Q100', 3: 'Q500' },
  landslide: { 1: 'very_high', 2: 'high', 3: 'medium' },
  wildfire: { 1: 'very_high', 2: 'high', 3: 'medium' },
};
const HIGH_WATER = ['discharge', 'water_level', 'sea_level'];

export interface StandingRisk {
  risk: Risk;
  degree: Degree;
  row: ExposureItem;
}
/** The municipalities of a risk at one of its extents; undefined while they are loading. */
export type RowsOf = (risk: Risk, degree: Degree) => ExposureItem[] | undefined;
export type Strengths = Record<Risk, Map<number, Severity>>;

/** How strong the cause of each risk is, by municipality; those without one are left out. A municipality is in ARSO's
 * area when its middle is; high water, measured or expected, counts in the municipality of the gauge: a warning as
 * yellow, an alarm as orange. */
export function strengths(
  centres: Map<number, [number, number] | null>,
  official: Official[],
  water: Alert[],
  municipalityAt: (lon: number, lat: number) => { entity_id: number } | undefined,
): Strengths {
  const out: Strengths = { flood: new Map(), landslide: new Map(), wildfire: new Map() };
  const raise = (risk: Risk, id: number, s: Severity) => {
    if (s > (out[risk].get(id) ?? 0)) out[risk].set(id, s);
  };
  for (const risk of RISKS)
    for (const o of official) {
      if (!CAUSES[risk].includes(o.hazard) || !o.geometry) continue;
      for (const [id, at] of centres) if (at && within(...at, o.geometry)) raise(risk, id, o.severity);
    }
  for (const a of water) {
    if (!HIGH_WATER.includes(a.quantity ?? '') || a.lon == null || a.lat == null) continue;
    const id = municipalityAt(a.lon, a.lat)?.entity_id;
    if (id !== undefined) raise('flood', id, a.level === 'alarm' ? 2 : 1);
  }
  return out;
}

/** The most people first, in turn one of each risk, so that none takes the room of the others. */
function inTurn(lists: StandingRisk[][]): StandingRisk[] {
  const best = lists.map((l) => [...l].sort((a, b) => b.row.people! - a.row.people!).slice(0, EACH));
  return Array.from({ length: EACH }, (_, i) => best.flatMap((l) => (l[i] ? [l[i]] : []))).flat();
}

/** The municipalities with the most people at each risk, whatever goes on, at the extent shown first. */
export function mostAtRisk(rowsOf: RowsOf): StandingRisk[] {
  return inTurn(
    RISKS.map((risk) =>
      (rowsOf(risk, START[risk]) ?? []).filter((r) => (r.people ?? 0) > 0).map((row) => ({ risk, degree: START[risk], row })),
    ),
  );
}

/** Those where a risk matters now, each with the people within the extent that its cause stands for. */
export function risksNow(rowsOf: RowsOf, strong: Strengths): StandingRisk[] {
  return inTurn(
    RISKS.map((risk) =>
      [...strong[risk]].flatMap(([id, s]): StandingRisk[] => {
        const degree = EXTENT[risk][s];
        const row = rowsOf(risk, degree)?.find((r) => r.municipality_id === id);
        return row && (row.people ?? 0) >= LEAST ? [{ risk, degree, row }] : [];
      }),
    ),
  );
}
