// The kinds of power plants: what makes the electricity. Each has a symbol and a colour of its own, the same on the
// map, in the list beside it, in the search and on the page of the plant. The kind comes from the API (D-163).
import type { TFunction } from 'i18next';

import type { Schemas } from '../../api/client';
import { plainCode } from '../../format';
import type { Glyph } from './glyphs';

export type PlantKind = Schemas['PlantKindCount']['code'];

/** Both types of plants: the large ones are critical places, the small ones are not. */
export const PLANT_TYPES = ['power_plant', 'small_power_plant'];

// ours, but the last; drawn as those of glyphs.ts
export const PLANT_GLYPHS: Record<PlantKind, Glyph> = {
  solar: { d: 'M7.5 4.2a3.3 3.3 0 1 1 0 6.6a3.3 3.3 0 1 1 0 -6.6ZM6.75 0.6L8.25 0.6L8.25 3L6.75 3ZM11.85 2.09L12.91 3.15L11.21 4.85L10.15 3.79ZM14.4 6.75L14.4 8.25L12 8.25L12 6.75ZM12.91 11.85L11.85 12.91L10.15 11.21L11.21 10.15ZM8.25 14.4L6.75 14.4L6.75 12L8.25 12ZM3.15 12.91L2.09 11.85L3.79 10.15L4.85 11.21ZM0.6 8.25L0.6 6.75L3 6.75L3 8.25ZM2.09 3.15L3.15 2.09L4.85 3.79L3.79 4.85Z', x: 7.5, y: 7.5, half: 6.9 }, // a sun
  wind: { d: 'M7.5 5.9L6.05 4.2L7.3 -0.6L8.55 4.2ZM7.5 5.9L9.7 5.49L13.23 8.98L8.45 7.66ZM7.5 5.9L6.75 8.01L1.97 9.32L5.5 5.84ZM7.5 4.75a1.15 1.15 0 1 1 0 2.3a1.15 1.15 0 1 1 0 -2.3ZM6.85 7.6H8.15L8.9 14.8H6.1Z', x: 7.5, y: 7.1, half: 7.3 }, // a turbine
  hydro: { d: 'M7.5.2C10 3.6 12.6 6.5 12.6 9.6a5.1 5.1 0 0 1-10.2 0C2.4 6.5 5 3.6 7.5.2ZM8.7 5.2 5 10H7.1L6.3 13.2 10 8.6H7.9Z', x: 7.5, y: 7.5, half: 7.1, odd: true }, // a drop with a bolt
  pumped: { d: 'M4.3.5 7.5 4.3H5.4V9H3.2V4.3H1.1ZM10.7 9 7.5 5.2H9.6V.5H11.8V5.2H13.9ZM.6 11.6c1.6-1.7 3.2-1.7 4.7-.3 1.500 1.300 2.900 1.300 4.300 0 1.500-1.400 3.200-1.400 4.800.3v2.500c-1.700-1.500-3-1.600-4.300-.4-1.600 1.500-3.700 1.500-5.300 0-1.300-1.200-2.500-1.100-4.200.4Z', x: 7.5, y: 7.4, half: 6.9 }, // up and down over water
  thermal: { d: 'M1 14.200V7.700L5 9.800V7.700L9 9.800V4.400H12.400L13.500 14.200ZM9.300 3.300C9.200 1.500 10.600.5 12 .9 12.700.2 14.300.4 14.300 1.700 14.300 2.900 13 3.300 12 3.100 11 3.900 10 3.700 9.300 3.300Z', x: 7.5, y: 7.4, half: 6.9 }, // a chimney
  nuclear: { d: 'M13.65 11.05a7.1 2.9 30 1 1 -12.3 -7.1a7.1 2.9 30 1 1 12.3 7.1ZM12.57 10.42a5.85 1.75 30 1 0 -10.13 -5.85a5.85 1.75 30 1 0 10.13 5.85ZM7.5 14.6a7.1 2.9 90 1 1 -0 -14.2a7.1 2.9 90 1 1 0 14.2ZM7.5 13.35a5.85 1.75 90 1 0 -0 -11.7a5.85 1.75 90 1 0 0 11.7ZM1.35 11.05a7.1 2.9 150 1 1 12.3 -7.1a7.1 2.9 150 1 1 -12.3 7.1ZM2.43 10.42a5.85 1.75 150 1 0 10.13 -5.85a5.85 1.75 150 1 0 -10.13 5.85ZM7.5 6.05a1.45 1.45 0 1 1 0 2.9a1.45 1.45 0 1 1 0 -2.9Z', x: 7.5, y: 7.5, half: 7 }, // an atom
  biomass: { d: 'M13.900 1C14.300 7.500 12 12.300 7.300 12.300 5.900 12.300 4.900 11.900 4.200 11.300L2.300 14.200.9 13.300 3 10.200C1.200 5.200 6 1.600 13.900 1ZM11 3.800C8 5.200 5.700 7.300 4.300 9.600L4.900 10C6.600 7.800 8.600 5.800 11 3.800Z', x: 7.5, y: 7.6, half: 6.9, odd: true }, // a leaf
  biogas: { d: 'M1 14V9.600A6.500 6.500 0 0 1 14 9.600V14ZM7.500 5.300C9 7 10.200 8.300 10.200 9.900A2.700 2.700 0 0 1 4.800 9.900C4.800 8.900 5.300 8.200 5.900 7.500 6.100 8.200 6.400 8.500 6.800 8.600 6.700 7.300 6.900 6.200 7.500 5.300ZM4.2 0.7a1.1 1.1 0 1 1 0 2.2a1.1 1.1 0 1 1 0 -2.2ZM9.6 0.2a1.1 1.1 0 1 1 0 2.2a1.1 1.1 0 1 1 0 -2.2Z', x: 7.5, y: 7.2, half: 6.9, odd: true }, // a digester with a flame
  waste: { d: 'M5.300.7H9.700V2.200H13.500V4.200H1.500V2.200H5.300ZM2.500 5.200H12.500L11.700 14.300H3.300ZM5 6.700 5.300 12.800H6.400L6.200 6.700ZM8.800 6.700 8.600 12.800H9.700L10 6.700Z', x: 7.5, y: 7.5, half: 6.9, odd: true }, // a bin
  other: { d: 'M6 0C6 0 4 8 4 8C4 8 7 8 7 8C7 8 5 15 5 15C5 15 11 6 11 6C11 6 8 6 8 6C8 6 11 0 11 0C11 0 6 0 6 0z', x: 7.5, y: 7.5, half: 6.43 }, // Temaki: power
};

/** In the order of the list beside the map. */
export const PLANT_KINDS = Object.keys(PLANT_GLYPHS) as PlantKind[];

export const isPlantKind = (x: unknown): x is PlantKind => typeof x === 'string' && x in PLANT_GLYPHS;
export const plantColour = (kind: PlantKind) => `var(--plant-${kind})`;

/** The word for what something is: of a power plant its kind, else its type. */
export function typeWord(t: TFunction, type: string, kind?: string | null, named?: (type: string) => string): string {
  if (isPlantKind(kind)) return t(`plantKind.${kind}`);
  return named ? named(type) : t(`entityType.${type}`, { defaultValue: plainCode(type) });
}
