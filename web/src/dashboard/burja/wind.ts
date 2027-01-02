// The wind of the scene, and the physics of the force it has. Speeds are in m/s, shown in km/h.
import { kmh } from '../../format';
import { clamp } from '../radiation/air';

export { kmh };

/** The scene looks this way from the station (scripts/build_burja_scene.py), so the wind has a side in it. */
const LOOKS = 14;
/** How the wind crosses the picture: -1 straight to the left, 1 straight to the right, 0 to us or away from us. */
export const across = (from: number) => Math.cos(((from + 180 - (LOOKS + 90)) * Math.PI) / 180);

/** How much burja there is, 0 to 1: a strong wind from between north and east. It moves the cloud cap, which is drawn. */
export function burjaness(gust: number, from: number): number {
  const side = clamp(1 - Math.max(0, Math.abs(from - 65) - 45) / 30);
  return clamp((gust - 8) / 14) * side;
}

/** Between two readings the wind is not known: it is drawn to swell from the mean to the gust and back. */
export function swell(seconds: number): number {
  const s = 0.5 + 0.28 * Math.sin(seconds * 0.9) + 0.17 * Math.sin(seconds * 2.3 + 1.3) + 0.12 * Math.sin(seconds * 5.1 + 0.4);
  return clamp(s) ** 1.4;
}

/** kg/m³, air at 10 °C at the height of Podnanos. */
export const AIR = 1.23;
/** What the wind pushes: the area that faces it, m², and the drag coefficient of its shape. Assumed and
 *  rounded; the umbrella with its open side to the wind, as a hollow half-sphere. */
export const THINGS = {
  person: { area: 0.7, drag: 1.1 },
  umbrella: { area: 0.8, drag: 1.3 },
  lorry: { area: 39, drag: 1.1 },
} as const;
export type Thing = keyof typeof THINGS;
/** kg, of the person who leans into the wind. */
export const WEIGHT = 75;
const G = 9.81;

/** Newtons, in a steady wind that meets the thing squarely. */
export const force = (thing: Thing, ms: number) => 0.5 * AIR * ms * ms * THINGS[thing].area * THINGS[thing].drag;
/** The same force as the weight of so many kilograms. */
export const asWeight = (newtons: number) => newtons / G;
/** Degrees a person has to lean so as not to be blown over. */
export const lean = (ms: number) => (Math.atan(force('person', ms) / (WEIGHT * G)) * 180) / Math.PI;
