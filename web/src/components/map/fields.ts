// A quantity over the whole country, from the API's packed grid to the map's picture and its legend.
import type { MapField } from '../../api/queries';
import type { FieldPicture } from './Leaflet';

const SEQ = [1, 2, 3, 4, 5, 6].map((i) => `var(--seq-${i})`);
const HEAT = [1, 2, 3, 4, 5, 6].map((i) => `var(--heat-${i})`);
const DIV = [1, 2, 3, 4, 5, 6, 7].map((i) => `var(--div-${i})`);

/** Cold and warm around 0 °C: the part of the two-sided ramp that the scale covers. */
function aroundZero(min: number, max: number): string[] {
  if (min >= 0) return DIV.slice(3);
  if (max <= 0) return DIV.slice(0, 4);
  const widest = Math.max(-min, max);
  const from = 3 - Math.max(1, Math.round((3 * -min) / widest));
  const to = 3 + Math.max(1, Math.round((3 * max) / widest));
  return DIV.slice(from, to + 1);
}

export function coloursOf(field: Pick<MapField, 'id' | 'min' | 'max'>): string[] {
  if (field.id === 'air_temperature' || field.id === 'temperature_climate') return aroundZero(field.min, field.max);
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
