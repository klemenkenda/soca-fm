// Two weeks in a table row: a week measured, the line where the forecast was issued, the forecast
// dashed with its band. The numbers are in the row beside it, and the whole chart behind the link.
import type { ForecastCurve } from '../../api/queries';
import css from './status.module.css';

const W = 210;
const H = 44;
const PAD = 3;

type Values = (number | null)[];

/** The points of a line, broken where a value is missing. A forecast has no gaps: where it says a value a day,
 * the places between them are empty, and `joined` draws through. */
export function path(values: Values, x: (i: number) => number, y: (v: number) => number, joined = false): string {
  if (joined)
    return values
      .flatMap((v, i) => (v == null ? [] : [`${x(i).toFixed(1)} ${y(v).toFixed(1)}`]))
      .map((p, i) => (i ? 'L' : 'M') + p)
      .join('');
  let out = '';
  values.forEach((v, i) => {
    if (v == null) return;
    out += `${i > 0 && values[i - 1] != null ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
    // a value alone between two gaps would not be seen
    if ((i === 0 || values[i - 1] == null) && values[i + 1] == null) out += 'h1';
  });
  return out;
}

export function SmallCurve({ curve, label }: { curve: ForecastCurve; label: string }) {
  const all = [...curve.past, ...curve.p10, ...curve.p50, ...curve.p90].filter((v): v is number => v != null);
  if (all.length === 0) return null;
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const n = curve.past.length;
  const x = (i: number) => ((i + 0.5) / n) * W;
  // a series that does not move is a flat line in the middle, not noise from edge to edge
  const span = Math.max(hi - lo, Math.abs(hi) * 0.02, 1e-9);
  const y = (v: number) => H / 2 - ((v - (hi + lo) / 2) / span) * (H - 2 * PAD);
  const both = curve.p10.map((v, i) => (v != null && curve.p90[i] != null ? i : -1)).filter((i) => i >= 0);
  const band = [...both.map((i) => [i, curve.p90[i]!]), ...[...both].reverse().map((i) => [i, curve.p10[i]!])];
  return (
    <svg className={css.curve} viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={label}>
      {band.length > 2 && (
        <polygon points={band.map(([i, v]) => `${x(i!).toFixed(1)},${y(v!).toFixed(1)}`).join(' ')} />
      )}
      <line x1={W / 2} x2={W / 2} y1={0} y2={H} />
      <path d={path(curve.past, x, y)} />
      <path d={path(curve.p50, x, y, true)} data-forecast="" />
    </svg>
  );
}
