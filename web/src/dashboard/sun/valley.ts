// The points of the painted valley (scripts/build_sun_price_scene.py), in its own units.
export const SIZE = { width: 1600, height: 760 };
/** The front corner of each house and its size. */
export const HOUSES = [
  [612, 398, 15], [660, 396, 14], [560, 402, 16], [705, 401, 16], [508, 408, 18], [640, 410, 19], [585, 416, 20], [745, 412, 19],
  [690, 422, 22], [530, 428, 23], [780, 430, 23], [610, 436, 25], [700, 446, 27], [850, 440, 22],
] as const; // prettier-ignore
/** The windows of a house that light up at night: x, y and size. */
export const windowsOf = ([x, y, s]: (typeof HOUSES)[number]) => {
  const n = s * 0.13;
  const [w, long, h, back] = [s * 0.8, s * 1.25, s * 0.62, s * 0.16];
  return [
    ...[0.22, 0.62].map((p) => [x + w * p, y - h * 0.42 - n, n] as const),
    ...[0.2, 0.5, 0.8].map((p) => [x + w + long * p, y - back * p - h * 0.42 - n, n] as const),
  ];
};
/** The openings of the dam, from the powerhouse outwards. */
export const GATES = [4, 3, 2, 1, 0].map((i) => ({ x: 1066 + i * 37, width: 25, top: 458, foot: 512 }));
export const RIVER = 'M1062 508L1312 508L1390 560L1500 640L1640 770L1010 770L1012 690L1030 600L1046 545Z';
/** The rows of the solar field: low and high edge. */
export const ROWS = [[742, 700], [672, 640], [616, 591], [571, 551], [535, 519], [506, 493]].map(([low, high]) => {
  const s = (low! - 384) / 358;
  const [left, right, tilt] = [250 - 330 * s, 700 + 210 * s, 26 * s];
  return `M${left} ${low}L${right} ${low}L${right + tilt} ${high}L${left + tilt} ${high}Z`;
}); // prettier-ignore
/** The wires, from the valley out of the picture. */
export const WIRES = [
  [-0.2, 0.97], [0.2, 0.97], [-0.3, 0.82], [0.3, 0.82], [-0.24, 0.67], [0.24, 0.67],
].map(([arm, up]) => {
  const at = [[1190, 384, 62], [1286, 378, 96], [1436, 400, 160], [1640, 470, 270]].map(([x, y, s]) => [x! + s! * arm!, y! - s! * up!] as const);
  return at.slice(1).reduce((d, [x, y], i) => {
    const [px, py] = at[i]!;
    return `${d}Q${((px + x) / 2).toFixed(1)} ${((py + y) / 2 + (x - px) * 0.13).toFixed(1)} ${x.toFixed(1)} ${y.toFixed(1)}`;
  }, `M${at[0]![0].toFixed(1)} ${at[0]![1].toFixed(1)}`);
}); // prettier-ignore
