// A quantity over the whole country, from the API's packed grid to the map's picture and its legend.
import type { MapField } from '../../api/queries';
import { temperatureColour } from '../../colours';
import { WIND } from '../overview/geo';
import type { FieldPicture } from './Leaflet';

const SEQ = [1, 2, 3, 4, 5, 6].map((i) => `var(--seq-${i})`);
const HEAT = [1, 2, 3, 4, 5, 6].map((i) => `var(--heat-${i})`);

/** The fixed colours of the degrees between two temperatures, close enough together to be drawn as a ramp. */
const degrees = (min: number, max: number): string[] =>
  Array.from({ length: 17 }, (_, i) => temperatureColour(min + (i / 16) * (max - min)));

export function coloursOf(field: Pick<MapField, 'id' | 'min' | 'max'>): string[] {
  if (field.id === 'air_temperature' || field.id === 'temperature_climate') return degrees(field.min, field.max);
  if (field.id.startsWith('wind')) return WIND;
  return field.id === 'pm10' ? HEAT : SEQ;
}

/** The value a step stands for. */
export const valueOf = (field: Pick<MapField, 'min' | 'max'>, step: number) =>
  field.min + ((step - 1) / 254) * (field.max - field.min);

export function fieldOf(field: MapField, say: (value: number) => string): FieldPicture {
  const [[s, w], [n, e]] = field.bounds as [[number, number], [number, number]];
  return {
    bounds: [
      [s, w],
      [n, e],
    ],
    nx: field.nx,
    ny: field.ny,
    steps: Uint8Array.from(atob(field.values), (c) => c.charCodeAt(0)),
    colours: coloursOf(field),
    say: (step) => say(valueOf(field, step)),
  };
}

/** The count that 98 of 100 cells do not exceed. */
export function busy(counts: number[]): number {
  const sorted = [...counts].sort((a, b) => a - b);
  return sorted[Math.floor((sorted.length - 1) * 0.98)] ?? 1;
}
