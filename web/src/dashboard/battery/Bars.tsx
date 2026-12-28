import { Plot } from '../buoy/parts';
import { useWords } from '../radiation/words';
import css from './battery.module.css';
import { steps } from './Results';

const [HEIGHT, LEFT, RIGHT, TOP, FOOT] = [240, 70, 6, 12, 24];

/** Twelve sums as bars. `whole` stands above them until a month is pointed at. */
export function Bars({ values, label, whole }: { values: number[]; label: string; whole: string }) {
  const { t, num, month } = useWords();
  const eur = (v: number) => t('gridBattery.eur', { v: num(v) });
  const names = values.map((_, i) => month(Date.UTC(2026, i, 15)));
  const [least, most] = [Math.min(0, ...values), Math.max(1, ...values)];
  const y = (v: number) => TOP + ((most - v) / (most - least)) * (HEIGHT - TOP - FOOT);
  return (
    <Plot height={HEIGHT} n={12} left={LEFT} right={RIGHT} label={label} read={(at) => (at === null ? whole : t('gridBattery.monthRead', { month: names[at], v: eur(values[at]!) }))}>
      {(width, at) => {
        const each = (width - LEFT - RIGHT) / 12;
        const bar = Math.min(24, each * 0.66);
        return (
          <>
            {steps(least, most).map((v) => (
              <g key={v}>
                <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} data-zero={Math.abs(v) < 1e-6 || undefined} />
                <text x={LEFT - 8} y={y(v) + 4} textAnchor="end">{eur(v)}</text>
              </g>
            ))}
            {values.map((v, i) => (
              <g key={i}>
                <rect x={LEFT + each * i + (each - bar) / 2} y={y(Math.max(v, 0))} width={bar} height={Math.max(1, Math.abs(y(v) - y(0)))} rx={3} className={css.month} data-on={at === i || undefined} />
                <text x={LEFT + each * (i + 0.5)} y={HEIGHT - 6} textAnchor="middle">{width < 400 ? names[i]!.slice(0, 1) : names[i]}</text>
              </g>
            ))}
          </>
        );
      }}
    </Plot>
  ); // prettier-ignore
}
