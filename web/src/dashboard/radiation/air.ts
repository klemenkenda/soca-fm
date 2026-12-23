// What moves the landscape, and the places in it that the drawing keeps to.
/** Where the field begins, and where the instrument stands, as shares of the picture. */
export const HORIZON = 0.6;
export const INSTRUMENT = { x: 0.5, y: 0.9 };
/** The height of a centimetre at the instrument, as a share of the picture: the snow stands as deep as it says. */
export const CM = 0.3 / 140;

export interface Air {
  /** mm in the half hour. */
  rain: number;
  /** cm on the ground. */
  snow: number;
  /** The moment, for the light: milliseconds UTC. */
  time: number;
  /** 0 to 1: a clear sky. */
  clear: number;
  /** 0 to 1: how much stands still near the ground. */
  gather: number;
  /** nSv/h above the level without rain: what the rain has brought down. */
  lying: number;
  /** 0 to 1: what comes out of the ground, less what the snow keeps back. */
  ground: number;
}

export const clamp = (v: number) => Math.min(1, Math.max(0, v));
const [LATITUDE, LONGITUDE] = [(46.1 * Math.PI) / 180, 14.8];
/** Where the sun stands over the middle of Slovenia: the sine of its height, and its way from rise (0) to set (1). */
export function sunAt(ms: number) {
  const d = new Date(ms);
  const day = (ms - Date.UTC(d.getUTCFullYear(), 0, 1)) / 86_400_000 + 1;
  const turn = (2 * Math.PI * (day - 81)) / 364;
  const tilt = ((23.44 * Math.PI) / 180) * Math.sin(turn);
  // the sun is up to a quarter of an hour before or behind the clock
  const minutes = 9.87 * Math.sin(2 * turn) - 7.53 * Math.cos(turn) - 1.5 * Math.sin(turn);
  const angle = (((ms / 3_600_000 + LONGITUDE / 15 + minutes / 60) % 24) - 12) * (Math.PI / 12);
  const height = Math.sin(LATITUDE) * Math.sin(tilt) + Math.cos(LATITUDE) * Math.cos(tilt) * Math.cos(angle);
  const half = Math.acos(-Math.tan(LATITUDE) * Math.tan(tilt));
  return { height, way: clamp(0.5 + angle / (2 * half)) };
}
/** How light it is, 0 to 1: dark until the sun is 7 degrees below the horizon, nearly day when it rises. */
export const daylight = (ms: number) => clamp((sunAt(ms).height + 0.12) / 0.14);
