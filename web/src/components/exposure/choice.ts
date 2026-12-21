// What the reader of an exposure dashboard chose: hazard, degree, measure, municipality, building. All of it is in
// the address, so that the map, the numbers and the lists follow it and it can be shared.
import { useSearchParams } from 'react-router';

import type { ExposureItem } from '../../api/queries';
import { formatNumber } from '../../format';

/** The degrees of each hazard, the worst first; each holds those before it. The one in `START` is shown first. */
export const DEGREES = {
  flood: ['Q10', 'Q100', 'Q500'],
  landslide: ['very_high', 'high', 'medium'],
  wildfire: ['very_high', 'high', 'medium', 'low'],
} as const;
export type Hazard = keyof typeof DEGREES;
export type Degree = (typeof DEGREES)[Hazard][number];
export const HAZARDS = Object.keys(DEGREES) as Hazard[];
export const START: Record<Hazard, Degree> = { flood: 'Q100', landslide: 'high', wildfire: 'high' };
/** Hazards whose map does not cover the country: outside it nothing is known. */
export const MAPPED_IN_PART: Record<Hazard, boolean> = { flood: true, landslide: true, wildfire: false };

export const MEASURES = ['people', 'people_share', 'buildings', 'buildings_share'] as const;
export type Measure = (typeof MEASURES)[number];

const isHazard = (text: string | null): text is Hazard => text != null && text in DEGREES;

export function useExposureChoice(first: Hazard) {
  const [params, setParams] = useSearchParams();
  const asked = params.get('hazard');
  const hazard = isHazard(asked) ? asked : first;
  const degree = (DEGREES[hazard] as readonly Degree[]).find((d) => d === params.get('degree')) ?? START[hazard];
  const measure = MEASURES.find((m) => m === params.get('measure')) ?? 'people';
  const id = (key: string) => {
    const n = Number(params.get(key));
    return Number.isInteger(n) && n > 0 ? n : null;
  };
  /** Changes the address; null takes a key out. */
  const set = (change: Record<string, string | number | null>) =>
    setParams(
      (before) => {
        const next = new URLSearchParams(before);
        for (const [key, value] of Object.entries(change))
          if (value === null) next.delete(key);
          else next.set(key, String(value));
        return next;
      },
      { replace: true },
    );
  return { hazard, degree, measure, municipality: id('municipality'), building: id('building'), set };
}

export function valueOf(row: ExposureItem, measure: Measure): number | null {
  const people = measure.startsWith('people');
  const [n, all] = people ? [row.people ?? 0, row.people_all ?? 0] : [row.n, row.n_all];
  if (!measure.endsWith('_share')) return n;
  return all > 0 ? (100 * n) / all : null;
}

/** Residents are an estimate: two significant figures say as much as is known. */
export function roundPeople(n: number): number {
  if (n < 10) return Math.round(n);
  const step = 10 ** (Math.floor(Math.log10(n)) - 1);
  return Math.round(n / step) * step;
}

export function sayValue(value: number | null, measure: Measure, lang: string): string {
  if (value === null) return '–';
  if (measure.endsWith('_share')) return `${formatNumber(value, lang, value < 10 ? 1 : 0)} %`;
  return formatNumber(measure === 'people' ? roundPeople(value) : value, lang, 0);
}

/** The part of a municipality's buildings that the hazard's map covers, 0 to 1; 1 where the map has no edge. */
export function coverOf(valid: ExposureItem[] | undefined): (id: number | null | undefined) => number {
  if (!valid) return () => 1;
  const share = new Map(valid.map((r) => [r.municipality_id, r.n_all > 0 ? r.n / r.n_all : 0]));
  return (id) => share.get(id) ?? 0;
}
