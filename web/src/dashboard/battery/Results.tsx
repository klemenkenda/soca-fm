// The money since the purchase, year by year, and where that of the first year goes.
import { line, Plot, Table } from '../buoy/parts';
import { useWords } from '../radiation/words';
import css from './battery.module.css';
import type { Result, Year } from './data';

const [HEIGHT, LEFT, RIGHT, TOP, FOOT] = [260, 78, 12, 10, 24];
/** Round steps for sums of any size. */
export function steps(low: number, high: number, most = 5): number[] {
  const raw = Math.max(1e-9, high - low) / most;
  const ten = 10 ** Math.floor(Math.log10(raw));
  const step = ten * [1, 2, 5, 10].find((s) => s * ten >= raw)!;
  const out = [];
  for (let v = Math.ceil(low / step) * step; v <= high + 1e-9; v += step) out.push(v);
  return out;
}

export function Cash({ low, mid, high, income }: { low: Result; mid: Result; high: Result; income: [number, number, number] }) {
  const { t, num } = useWords();
  const eur = (v: number) => t('gridBattery.eur', { v: num(v) });
  const [a, m, b] = [low, mid, high].map((r) => [-r.investment, ...r.years.map((y) => y.sum)]) as [number[], number[], number[]];
  const n = m.length;
  const least = Math.min(0, ...a, ...b);
  const most = Math.max(1, ...a, ...b);
  const pad = (most - least) * 0.05;
  const y = (v: number) => TOP + ((most + pad - v) / (most - least + 2 * pad)) * (HEIGHT - TOP - FOOT);
  return (
    <>
      <h3>{t('gridBattery.cash')}</h3>
      <Plot
        height={HEIGHT} n={n} left={LEFT} right={RIGHT} label={t('gridBattery.cashLabel')}
        read={(at) => t('gridBattery.cashRead', { year: at ?? n - 1, mid: eur(m[at ?? n - 1]!), low: eur(a[at ?? n - 1]!), high: eur(b[at ?? n - 1]!), income: num(income[1]) })}
      >
        {(width, at) => {
          const x = (i: number) => LEFT + ((i + 0.5) / n) * (width - LEFT - RIGHT);
          const of = (v: number[]) => v.map((s, i): [number, number] => [x(i), y(s)]);
          return (
            <>
              {steps(least - pad, most + pad).map((v) => (
                <g key={v}>
                  <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} data-zero={Math.abs(v) < 1e-6 || undefined} />
                  <text x={LEFT - 8} y={y(v) + 4} textAnchor="end">{eur(v)}</text>
                </g>
              ))}
              {m.map((_, i) => i % Math.ceil(n / (width < 500 ? 6 : 16)) === 0 && <text key={i} x={x(i)} y={HEIGHT - 6} textAnchor="middle">{i}</text>)}
              <path d={`${line(of(b))}${line([...of(a)].reverse()).replace('M', 'L')}Z`} className={css.band} />
              <path d={line(of(m))} className={css.mid} />
              {at !== null && <path d={`M${x(at)} ${TOP}V${HEIGHT - FOOT}`} className={css.cursor} />}
              <circle cx={x(at ?? n - 1)} cy={y(m[at ?? n - 1]!)} r={4.5} className={css.dot} />
            </>
          );
        }}
      </Plot>
      <ul className={css.key}>
        <li><i className={css.midKey} />{t('gridBattery.midKey', { v: num(income[1]) })}</li>
        <li><i className={css.bandKey} />{t('gridBattery.bandKey', { low: num(income[0]), high: num(income[2]) })}</li>
        <li>{t('gridBattery.axis')}</li>
      </ul>
      <Table
        head={[t('gridBattery.year'), t('gridBattery.trade'), t('gridBattery.network'), t('gridBattery.feesShort'), t('gridBattery.fixed'), t('gridBattery.net'), t('gridBattery.sum')]}
        rows={mid.years.map((v, i) => [i + 1, ...[v.trade, -v.networkEnergy - v.networkPower, -v.fees, -v.fixed, v.net, v.sum].map(eur)])}
      />
    </>
  ); // prettier-ignore
}

/** The first year as steps down from the income to what is left. */
export function First({ year, investment, income }: { year: Year; investment: number; income: number }) {
  const { t, num } = useWords();
  const eur = (v: number) => t('gridBattery.eur', { v: num(v) });
  let at = 0;
  const rows = ([['trade', year.trade], ['networkEnergy', -year.networkEnergy], ['networkPower', -year.networkPower], ['fees', -year.fees], ['fixed', -year.fixed]] as const).map(([key, v]) => {
    const from = at;
    at += v;
    return { key, v, a: Math.min(from, at), b: Math.max(from, at) };
  });
  const all = [...rows, { key: 'net' as const, v: year.net, a: Math.min(0, year.net), b: Math.max(0, year.net) }];
  const least = Math.min(0, ...all.map((r) => r.a));
  const span = Math.max(1, ...all.map((r) => r.b)) - least;
  return (
    <>
      <h3>{t('gridBattery.first')}</h3>
      <dl className={css.steps}>
        {all.map((r) => (
          <div key={r.key} data-kind={r.key === 'trade' ? 'in' : r.key !== 'net' ? 'out' : r.v < 0 ? 'loss' : 'left'}>
            <dt>{t(`gridBattery.${r.key}`)}</dt>
            <dd>
              <span aria-hidden="true"><i style={{ left: `${(100 * (r.a - least)) / span}%`, width: `${(100 * (r.b - r.a)) / span}%` }} /></span>
              <strong>{eur(r.v)}</strong>
            </dd>
          </div>
        ))}
      </dl>
      <p className={css.note}>{t('gridBattery.firstNote', { v: num(income), investment: eur(investment) })}</p>
    </>
  ); // prettier-ignore
}
