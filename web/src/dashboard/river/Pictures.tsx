// The numbers behind the scene: the highest floods since 1959, and in which months the Krka stands high.
import { useThresholds } from '../../api/queries';
import { formatNumber } from '../../format';
import { monthName, Plot, Table } from '../buoy/parts';
import css from '../lake/lake.module.css';
import { choose, COMPARABLE, useFollowing, type River } from './data';
import own from './river.module.css';
import { useWords } from './words';

/** ARSO's first high-water level; without an answer nothing is counted. */
function useFirst(river: River): number | null {
  const { lang } = useWords();
  return useThresholds(river.live ?? 0, lang).data?.items.find((r) => r.unit === 'cm')?.value ?? null;
}

export function Floods({ river }: { river: River }) {
  const { t, cm, day } = useWords();
  const first = useFirst(river);
  const index = useFollowing(river);
  if (first === null) return <p>{t('town.noLevels')}</p>;
  const floods = river.greatest(first, 10);
  const most = floods[0]?.top ?? 1;
  return (
    <>
      <p className={css.read}>{t('town.floodsSay', { year: COMPARABLE })}</p>
      <ol className={own.floods}>
        {floods.map((f) => (
          <li key={f.on}>
            <button type="button" aria-pressed={index === f.on} onClick={() => choose(f.on)}>
              <span>{day(river, f.on)}</span>
              <i style={{ width: `${(f.top / most) * 100}%` }} />
              <strong>{cm(f.top)}</strong>
              <small>{t('town.floodDays', { count: f.days })}</small>
            </button>
          </li>
        ))}
      </ol>
      <div className={css.notes}>
        <p>{t('town.floodsNote', { v: cm(first) })}</p>
      </div>
    </>
  );
}

const [LEFT, RIGHT, UP, DOWN, HIGH] = [40, 8, 12, 26, 300];
export function Months({ river }: { river: River }) {
  const { t, lang, cm } = useWords();
  const first = useFirst(river);
  if (first === null) return <p>{t('town.noLevels')}</p>;
  const shares = river.byMonth(first).map((s) => (s === null ? null : s * 100));
  const top = Math.max(4, Math.ceil(Math.max(...shares.map((s) => s ?? 0)) / 2) * 2);
  const y = (v: number) => UP + (1 - v / top) * (HIGH - UP - DOWN);
  const pct = (v: number | null) => (v === null ? '–' : `${formatNumber(v, lang, 1)} %`);
  return (
    <>
      <Plot
        height={HIGH}
        n={12}
        left={LEFT}
        right={RIGHT}
        label={t('town.monthsLabel')}
        read={(k) => <p className={css.read}>{k === null ? t('town.monthsSay', { v: cm(first), year: COMPARABLE }) : t('town.monthSays', { month: monthName(k, lang), share: pct(shares[k]!) })}</p>}
      >
        {(width, at) => {
          const step = (width - LEFT - RIGHT) / 12;
          return (
            <>
              {[0, top / 2, top].map((v) => (
                <g key={v}>
                  <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
                  <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                    {pct(v)}
                  </text>
                </g>
              ))}
              {shares.map((s, k) => (
                <g key={k}>
                  {s !== null && <rect x={LEFT + k * step + step * 0.16} y={y(s)} width={step * 0.68} height={y(0) - y(s)} rx="2" className={own.bar} data-on={k === at || undefined} />}
                  {(width > 460 || k % 2 === 0) && (
                    <text x={LEFT + (k + 0.5) * step} y={HIGH - 8} textAnchor="middle">
                      {monthName(k, lang)}
                    </text>
                  )}
                </g>
              ))}
            </>
          );
        }}
      </Plot>
      <Table head={[t('town.month'), t('town.share')]} rows={shares.map((s, k) => [monthName(k, lang), pct(s)])} />
    </>
  );
}
