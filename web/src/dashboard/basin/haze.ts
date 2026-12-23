// The haze in the basin, from three thermometers and the dust (D-189). Its height is drawn, not measured.
import { clamp } from '../radiation/air';

/** Metres above the sea of the eye, as in scripts/build_basin_scene.py. */
export const EYE = 1000;
const [NEAR, FAR] = [900, 52_000];

export interface Weather {
  city: number;
  hill: number;
  mountain: number;
  /** m/s */
  wind: number;
  /** mm in the hour */
  rain: number;
  /** µg/m³ */
  pm10: number;
  /** Whether the three temperatures are known; in the days to come they are not, and no lid is drawn. */
  known: boolean;
  /** Milliseconds UTC, for the light. */
  time: number;
}

/** 0 to 1: how much of a lid there is. Usually it gets about 0.65 °C colder every 100 m; from the city to Krvavec that is 9 °C. */
export const lid = (w: Weather) => (w.known ? clamp((w.mountain - w.city + 3) / 6) : 0);

/** Metres above the sea to which the haze reaches: below Topol when it is warmer there than in the city, above it when not. */
export function reach(w: Weather): number {
  const under = 460 + 330 * clamp((w.city - w.hill + 2) / 5);
  return under + (760 - under) * (1 - lid(w));
}

/** How many metres of haze take away two thirds of what lies behind. Drawn denser than the eye would see it. */
export const clearness = (w: Weather) => {
  return (2_600_000 / Math.max(5, w.pm10) ** 1.7) * (1 - 0.6 * lid(w)) * (w.rain > 0.1 ? 0.7 : 1);
};

/** 0 to 1: how much of a point at `height` metres and `away` metres the haze covers, seen from the eye. */
export function cover(height: number, away: number, top: number, clear: number, soft = 26): number {
  const deep = soft * Math.log1p(Math.exp((top - height) / soft)); // the upper edge is soft, and without a lid very soft
  return 1 - Math.exp(-(away * Math.min(1, deep / Math.max(60, EYE - height))) / clear);
}

export interface Depth {
  width: number;
  height: number;
  /** Metres above the sea; 0 is the sky. */
  high: Float32Array;
  away: Float32Array;
}
/** Reads the picture `depth.png` of the script. */
export function depthOf(data: Uint8ClampedArray, width: number, height: number): Depth {
  const [high, away] = [new Float32Array(width * height), new Float32Array(width * height)];
  for (let i = 0; i < high.length; i++) {
    high[i] = data[4 * i]! * 256 + data[4 * i + 1]!;
    away[i] = NEAR * (FAR / NEAR) ** (data[4 * i + 2]! / 250);
  }
  return { width, height, high, away };
}

/** The haze as a picture: `out` is RGBA. `drift` moves the waves on its upper side. */
export function lay(d: Depth, w: Weather, day: number, drift: number, out: Uint8ClampedArray) {
  const [top, clear, much] = [reach(w), clearness(w), lid(w)];
  const soft = 26 + 130 * (1 - much);
  const [r, g, b] = [26 + 198 * day, 32 + 188 * day, 46 + 168 * day];
  for (let y = 0, i = 0; y < d.height; y++) {
    for (let x = 0; x < d.width; x++, i++) {
      const h = d.high[i]!;
      if (h === 0 || h > top + 6 * soft) {
        out[4 * i + 3] = 0;
        continue;
      }
      const away = d.away[i]!;
      const across = ((x / d.width - 0.5) * away) / 1000;
      const wave = 20 * Math.sin(across * 1.7 + drift) + 14 * Math.sin(away / 900 - drift * 0.7 + across) + 9 * Math.sin(across * 4.1 - away / 420 + drift * 1.3);
      const c = cover(h, away, top + wave * much, clear, soft);
      const lit = 1 + 0.05 * much * day * (wave / 43);
      out[4 * i] = r * lit;
      out[4 * i + 1] = g * lit;
      out[4 * i + 2] = b * lit;
      out[4 * i + 3] = 255 * Math.min(0.97, c);
    }
  }
}
