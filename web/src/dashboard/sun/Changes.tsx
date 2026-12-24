// What goes together with 100 MW more sun: less over the borders, and a lower price here and in the neighbouring
// countries. The prices are there only once the store has those of all the neighbours; until then nothing is said of them.
import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { useWidth } from '../buoy/parts';
import shared from '../radiation/radiation.module.css';
import { useWords } from '../radiation/words';
import { steps, useSun, type Change } from './data';
import css from './sun.module.css';

export function Changes() {
  const { t, num, date } = useWords();
  return (
    <Answer query={useSun()}>
      {(d) => (
        <>
          <p className={css.result}>{t('sunPrice.instead')}</p>
          <p className={shared.lead}>{t('sunPrice.insteadMore', { v: num(-d.imports[0]!.change), mw: num(d.more_mw) })}</p>
          <Bars rows={d.imports} title={t('sunPrice.importsTitle', { mw: num(d.more_mw) })} names="border" digits={0} />
          <p className={css.credit}>{t('sunPrice.loose')}</p>
          {d.prices && (
            <section className={css.near}>
              <p className={css.result}>{t('sunPrice.near')}</p>
              <p className={shared.lead}>{t('sunPrice.nearMore')}</p>
              <Bars rows={d.prices} title={t('sunPrice.pricesTitle', { mw: num(d.more_mw) })} names="zone" digits={1} />
              <p className={css.credit}>{t('sunPrice.priceCredit')}</p>
            </section>
          )}
          <div className={shared.notes}>
            <p>{t('sunPrice.period', { first: date(Date.parse(d.first)), last: date(Date.parse(d.end) - 1), studied: date(Date.parse(`${d.studied}T12:00Z`)) })}{d.left_out > 0 && ` ${t('sunPrice.leftOut', { count: d.left_out })}`}</p>
            <details>
              <summary>{t('sunPrice.more')}</summary>
              <p>{t('sunPrice.fit')}</p>
              <p>{t('sunPrice.range')}</p>
            </details>
          </div>
          <Attribution credits={d.attribution} />
        </>
      )}
    </Answer>
  );
}

function Bars({ rows, title, names, digits }: { rows: Change[]; title: string; names: 'border' | 'zone'; digits: 0 | 1 }) {
  const { t, num } = useWords();
  const { ref, width } = useWidth();
  const left = width < 560 ? 104 : 150;
  const [low, high] = [Math.min(...rows.map((r) => r.low)) * 1.05, Math.max(0, ...rows.map((r) => r.high)) * 1.05];
  const x = (v: number) => left + ((v - low) / (high - low)) * (width - left - 64);
  const y = (i: number) => 34 + i * 38;
  const foot = y(rows.length) - 4;
  return (
    <div ref={ref}>
      {width > 0 && (
        <svg width={width} height={foot + 22} className={css.chart} role="img" aria-label={`${title}: ${rows.map((r) => `${t(`sunPrice.${names}.${r.place}`)} ${num(r.change, digits)}`).join(', ')}`}>
          <text x={0} y={13} className={css.panel}>
            {title}
          </text>
          {steps(low, high, width < 560 ? 4 : 6).map((v) => (
            <g key={v}>
              <path d={`M${x(v)} 24V${foot}`} className={css.rule} data-zero={v === 0 || undefined} />
              <text x={x(v)} y={foot + 16} textAnchor="middle">
                {num(v, digits)}
              </text>
            </g>
          ))}
          {rows.map((r, i) => (
            <g key={r.place}>
              <text x={left - 10} y={y(i) + 19} textAnchor="end" className={css.name}>
                {t(`sunPrice.${names}.${r.place}`)}
              </text>
              <rect x={x(Math.min(0, r.change))} width={Math.abs(x(r.change) - x(0))} y={y(i) + 4} height="22" className={css.less} data-own={i === 0 || undefined} />
              <path d={`M${x(r.low)} ${y(i) + 15}H${x(r.high)}M${x(r.low)} ${y(i) + 10}v10M${x(r.high)} ${y(i) + 10}v10`} className={css.range} />
              <text x={width} y={y(i) + 20} textAnchor="end" className={css.value}>
                {num(r.change, digits)}
              </text>
            </g>
          ))}
        </svg>
      )}
    </div>
  );
}
