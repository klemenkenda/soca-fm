// The gauge at Podbočje as a staff. Left of it the levels of ARSO, right what newspapers reported of the town: never alike.
import { REPORTED } from './data';
import css from './river.module.css';
import { useWords } from './words';

export const [LOWEST, HIGHEST] = [50, 480];
const [TOP, BOTTOM] = [16, 14];
const [X, WIDE] = [80, 46];

export interface Official {
  value: number;
  label: string;
}

export function Staff({ level, official, width, height }: { level: number; official: Official[]; width: number; height: number }) {
  const { t, cm, range } = useWords();
  const y = (v: number) => TOP + ((HIGHEST - v) / (HIGHEST - LOWEST)) * (height - TOP - BOTTOM);
  const at = y(Math.max(LOWEST, Math.min(HIGHEST, level)));
  const marks = Array.from({ length: (HIGHEST - LOWEST) / 10 + 1 }, (_, i) => LOWEST + i * 10);
  // the words of neighbours do not run into each other
  const said = REPORTED.reduce<((typeof REPORTED)[number] & { middle: number })[]>((all, r) => [...all, { ...r, middle: Math.min(y((r.low + r.high) / 2), (all.at(-1)?.middle ?? Infinity) - 31) }], []);
  return (
    <svg className={css.staff} width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={t('town.staffLabel', { v: cm(level) })}>
      <defs>
        <pattern id="town-said" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="2.4" height="6" className={css.said} />
        </pattern>
      </defs>
      <rect x={X} y={y(HIGHEST) - 8} width={WIDE} height={height - y(HIGHEST) + 8} rx="3" className={css.plate} />
      {marks.map((v) => (
        <g key={v}>
          <path d={`M${X} ${y(v)}h${v % 50 === 0 ? 14 : 8}`} className={css.mark} />
          {v % 50 === 0 && v > LOWEST && (
            <text x={X + WIDE - 4} y={y(v) + 4} textAnchor="end" className={css.figure}>
              {v}
            </text>
          )}
        </g>
      ))}
      <g className={css.water} style={{ transform: `translateY(${at}px)` }}>
        <rect x={X - 12} y="0" width={WIDE + 24} height={height} />
        <path d={`M${X - 12} 0h${WIDE + 24}`} />
      </g>
      {official.map((o) => (
        <g key={o.value}>
          <path d={`M${X - 22} ${y(o.value)}h22`} className={css.official} />
          <text x={X - 26} y={y(o.value) + 4} textAnchor="end">
            {cm(o.value)}
          </text>
          <title>{t('town.official', { what: o.label, v: cm(o.value) })}</title>
        </g>
      ))}
      {said.map((r) => (
        <g key={r.what} data-reached={level >= r.low || undefined} className={css.report}>
          <rect x={X + WIDE + 3} y={y(r.high) - (r.low === r.high ? 5 : 0)} width="9" height={Math.max(10, y(r.low) - y(r.high))} fill="url(#town-said)" />
          <path d={`M${X + WIDE + 13} ${y((r.low + r.high) / 2)}L${X + WIDE + 20} ${r.middle}`} className={css.link} />
          <text x={X + WIDE + 24} y={r.middle - 3}>
            {t(`town.short.${r.what}`)}
          </text>
          <text x={X + WIDE + 24} y={r.middle + 12} className={css.quiet}>
            {range(r)}
          </text>
        </g>
      ))}
    </svg>
  );
}
