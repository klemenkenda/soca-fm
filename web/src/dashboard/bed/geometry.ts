// The places in the picture of the bank, in points of 1200 x 600: the same numbers as in scripts/build_mura_scene.py.
export const [W, H] = [1200, 600];
/** Points of a centimetre in the plane of the cut. */
export const CM = 1.25;
/** Where the river ends for the eye: whatever lies behind the cut runs towards it. */
export const FAR = [430, 187] as const;
/** Where the water of the years compared with stood, whatever the flow: the picture shows that part of the bank. */
export const THEN = 300;
const LINE: readonly (readonly [number, number])[] = [
  [-60, 619], [0, 594], [140, 536], [300, 467], [430, 414], [560, 358], [700, 300], [800, 258], [868, 226], [915, 186], [965, 150], [1060, 131], [1200, 112], [1300, 100],
];

/** How far to the right the water reaches when it stands at this height of the picture. */
export function shore(y: number): number {
  const k = Math.max(1, LINE.findIndex(([, b]) => b <= y));
  const [[x0, y0], [x1, y1]] = [LINE[k - 1]!, LINE[k]!];
  return x0 + ((y - y0) / (y1 - y0)) * (x1 - x0);
}
const path = (points: readonly (readonly [number, number])[]) => `M${points.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join('L')}Z`;
/** The surface of the river, from the cut to its end. */
export const surface = (y: number) => path([[-60, y], [shore(y), y], [FAR[0], FAR[1]], [-60, FAR[1] + 6]]);
/** The water in the plane of the cut, down to the ground. */
export const face = (y: number) => path([[-60, y], [shore(y), y], ...[...LINE].filter(([, b]) => b > y).reverse()]);
/** What lies under the river behind the cut: only there so that nothing shines through. */
export const under = path([[-60, FAR[1] + 4], [FAR[0], FAR[1]], [LINE[0]![0], LINE[0]![1]]]);
/** The height in the picture of a level, given the one that stands at `THEN`. */
export const heightOf = (level: number, then: number) => THEN + (then - level) * CM;
