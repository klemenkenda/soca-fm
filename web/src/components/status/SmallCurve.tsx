// Two weeks in a table row: what was measured, a line where that ends, and from there on the forecast,
// dashed with its band; the two never lie over each other. The numbers are in the row beside it, and the whole chart behind the link.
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

/** A forecast goes on from the last measured value when that is no older than this many steps (three days). */
const NEAR = 24;

/** The forecast from the last measured value on: what it said of the time before is left out. */
export function after(curve: ForecastCurve): Pick<ForecastCurve, 'p10' | 'p50' | 'p90'> & { last: number } {
  const last = curve.past.findLastIndex((v) => v != null);
  const first = curve.p50.findIndex((v, i) => v != null && i > last);
  const cut = (values: Values) =>
    values.map((v, i) => (i > last ? v : i === last && first >= 0 && first - last <= NEAR ? curve.past[last]! : null));
  return { last, p10: cut(curve.p10), p50: cut(curve.p50), p90: cut(curve.p90) };
}

/** The last value a forecast says: where the series goes by the end of its horizon. */
export const endOf = (curve: ForecastCurve | undefined): number | null => curve?.p50.findLast((v) => v != null) ?? null;

/** Without a first value that stands alone, before a gap: it would be a speck at the edge. */
function withoutSpeck(values: Values): Values {
  const first = values.findIndex((v) => v != null);
  return first >= 0 && values[first + 1] === null ? values.map((v, i) => (i === first ? null : v)) : values;
}

export function SmallCurve({ curve, label }: { curve: ForecastCurve; label: string }) {
  const { last, p10, p50, p90 } = after(curve);
  const past = withoutSpeck(curve.past);
  const all = [...past, ...p10, ...p50, ...p90].filter((v): v is number => v != null);
  if (all.length === 0) return null;
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const n = curve.past.length;
  const x = (i: number) => ((i + 0.5) / n) * W;
  // a series that does not move is a flat line in the middle, not noise from edge to edge
  const span = Math.max(hi - lo, Math.abs(hi) * 0.02, 1e-9);
  const y = (v: number) => H / 2 - ((v - (hi + lo) / 2) / span) * (H - 2 * PAD);
  const both = p10.map((v, i) => (v != null && p90[i] != null ? i : -1)).filter((i) => i >= 0);
  const band = [...both.map((i) => [i, p90[i]!]), ...[...both].reverse().map((i) => [i, p10[i]!])];
  return (
    <svg className={css.curve} viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={label}>
      {band.length > 2 && (
        <polygon points={band.map(([i, v]) => `${x(i!).toFixed(1)},${y(v!).toFixed(1)}`).join(' ')} />
      )}
      {last >= 0 && <line x1={x(last)} x2={x(last)} y1={0} y2={H} />}
      <path d={path(past, x, y)} />
      <path d={path(p50, x, y, true)} data-forecast="" />
    </svg>
  );
}
