// The wells of a city beside the years of their archive, as `/org/{slug}/boards/city-water` gives them.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../../api/client';

export type CityWater = Schemas['CityWater'];
export type Well = Schemas['Well'];
export type WaterPlace = Schemas['WaterPlace'];

export function useCityWater(slug: string, area: 'own' | 'around') {
  return useQuery({
    queryKey: ['org-city-water', slug, area],
    queryFn: () => unwrap(api.GET('/api/v1/org/{slug}/boards/city-water', { params: { path: { slug }, query: { area } } })),
    staleTime: 600_000,
    refetchInterval: 1_800_000,
  });
}

export const CLASSES = ['muchLower', 'lower', 'usual', 'higher', 'muchHigher'] as const;
export type Class = (typeof CLASSES)[number] | 'unknown';

/** Usual is the middle half of the years; much lower or higher than what one year in ten has. */
export function classOf(well: Well): Class {
  if (!well.usual) return 'unknown';
  const [p10, p25, , p75, p90] = well.usual.levels as [number, number, number, number, number];
  const v = well.value;
  if (v < p25) return v < p10 ? 'muchLower' : 'lower';
  return v > p90 ? 'muchHigher' : v > p75 ? 'higher' : 'usual';
}

const DAY = 86_400_000;
/** The day of the year of "2026-12-30", 1 to 365. */
export const dayOfYear = (day: string): number => Math.min(365, (Date.parse(day) - Date.UTC(Number(day.slice(0, 4)), 0, 1)) / DAY + 1);

/** "30 Dec" for a day of the year. */
export const nameOfDay = (day: number, lang: string): string => new Date(Date.UTC(2025, 0, day)).toLocaleDateString(lang === 'sl' ? 'sl-SI' : 'en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });

/** A line through points in the order of time; it breaks where days are missing or a new year begins. */
export function pathOf(points: { x: number; y: number }[], gap: number): string {
  return points
    .map(({ x, y }, i) => {
      const before = points[i - 1];
      const joined = before !== undefined && x > before.x && x - before.x <= gap;
      return `${joined ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join('');
}
