// The numbers behind the map: a municipality beside the country through the years, and all municipalities as a table.
import { useState } from 'react';

import { Plot, Table } from '../buoy/parts';
import lake from '../lake/lake.module.css';
import { CHANGED, choose, indexOf, isRough, pricesOf, salesOf, useChoice, type Property, type Sold } from './data';
import { KindSwitch } from './MapView';
import css from './market.module.css';
import { useWords } from './words';

const [LEFT, RIGHT, UP, DOWN, HIGH] = [66, 14, 14, 26, 280];

/** A round top for the axis, with three equal steps. */
export function topOf(values: number[]): number {
  const most = Math.max(...values, 1);
  const step = [1, 2, 2.5, 5, 10].map((m) => m * 10 ** Math.floor(Math.log10(most / 3))).find((s) => s * 3 >= most)!;
  return step * 3;
}

/** Lines through neighbouring years only: a year without a price leaves a gap. */
export function linesOf(values: readonly (number | null)[]): [number, number][][] {
  const out: [number, number][][] = [];
  values.forEach((v, i) => {
    if (v === null) return;
    if (i && values[i - 1] !== null) out.at(-1)!.push([i, v]);
    else out.push([[i, v]]);
  });
  return out;
}

/** A price in a list: with a sign before it where few sales stand behind it. */
export const about = (v: number | null | undefined, s: Sold | undefined, write: (v: number) => string) => (v == null ? '–' : `${isRough(s) ? '≈ ' : ''}${write(v)}`);

export function History({ property }: { property: Property }) {
  const { t, num, price, sold } = useWords();
  const { kind, place } = useChoice();
  const { years, country } = property;
  const here = property.places.find((p) => p.entity_id === place);
  if (!country) return null;
  const rows = [{ name: t('market.country'), of: country, own: !here }, ...(here ? [{ name: here.name, of: here, own: true }] : [])];
  const marked = CHANGED.every((c) => years.includes(c));
  const inChange = (k: number) => marked && years[k]! >= CHANGED[0] && years[k]! <= CHANGED[1];
  const top = topOf(rows.flatMap((r) => pricesOf(r.of, kind).filter((v) => v !== null)));
  const y = (v: number) => UP + (1 - v / top) * (HIGH - UP - DOWN);
  return (
    <>
      <div className={css.controls}>
        <KindSwitch kind={kind} />
        <p className={css.names}>
          {rows.map((r) => (
            <span key={r.name}>
              <i data-own={r.own || undefined} />
              {r.name}
            </span>
          ))}
        </p>
      </div>
      <Plot
        height={HIGH} n={years.length} left={LEFT} right={RIGHT} label={t(`market.history.${kind}`)}
        read={(k) => (
          <p className={lake.read}>
            {k === null
              ? t(`market.history.${kind}`)
              : `${years[k]}: ${rows.map((r) => `${r.name} ${about(pricesOf(r.of, kind)[k], salesOf(r.of, kind)[k], (v) => price(v, kind))} (${t('market.soldShort', { n: sold(salesOf(r.of, kind)[k]) })})`).join(', ')}${inChange(k) ? `. ${t('market.changedShort')}` : ''}`}
          </p>
        )}
      >
        {(width, at) => {
          const step = (width - LEFT - RIGHT) / years.length;
          const x = (i: number) => LEFT + (i + 0.5) * step;
          const every = Math.max(1, Math.ceil(44 / step));
          return (
            <>
              {[0, 1, 2, 3].map((i) => (
                <g key={i}>
                  <path d={`M${LEFT} ${y((top * i) / 3)}H${width - RIGHT}`} className={css.rule} />
                  <text x={LEFT - 8} y={y((top * i) / 3) + 4} textAnchor="end">{num((top * i) / 3)}</text>
                </g>
              ))}
              {marked && (
                <g className={css.changed}>
                  <rect x={x(years.indexOf(CHANGED[0]))} y={UP} width={x(years.indexOf(CHANGED[1])) - x(years.indexOf(CHANGED[0]))} height={HIGH - UP - DOWN} />
                  <text x={(x(years.indexOf(CHANGED[0])) + x(years.indexOf(CHANGED[1]))) / 2} y={HIGH - DOWN - 8} textAnchor="middle">{t('market.changedShort')}</text>
                </g>
              )}
              {at !== null && <path d={`M${x(at)} ${UP}V${HIGH - DOWN}`} className={css.rule} />}
              {rows.map((r) => (
                <g key={r.name} className={css.line} data-own={r.own || undefined}>
                  {linesOf(pricesOf(r.of, kind)).map((l) => (
                    <g key={l[0]![0]}>
                      <polyline points={l.map(([i, v]) => `${x(i)},${y(v)}`).join(' ')} />
                      {l.map(([i, v]) => <circle key={i} cx={x(i)} cy={y(v)} r={i === at ? 5.5 : 4} />)}
                    </g>
                  ))}
                </g>
              ))}
              {years.map((v, i) => (years.length - 1 - i) % every === 0 && <text key={v} x={x(i)} y={HIGH - 8} textAnchor="middle">{v}</text>)}
            </>
          );
        }}
      </Plot>
      <p className={css.means}>
        {t('market.gap')} {t('market.roughSign')} {marked && t('market.changed')} {t('market.nominal')}
      </p>
      <Table
        head={[t('market.year'), ...rows.flatMap((r) => [`${r.name}, ${t(`market.unit.${kind}`)}`, `${r.name}, ${t('market.salesHead')}`])]}
        rows={years.map((v, i) => [v, ...rows.flatMap((r) => [about(pricesOf(r.of, kind)[i], salesOf(r.of, kind)[i], num), sold(salesOf(r.of, kind)[i])])]).reverse()}
      />
    </>
  ); // prettier-ignore
}

type By = 'name' | 'price' | 'sales';
export function Places({ property }: { property: Property }) {
  const { t, num, sold, lang } = useWords();
  const { kind, place, year } = useChoice();
  const [by, setBy] = useState<By>('price');
  const index = indexOf(property, year);
  const rows = property.places.map((p) => ({ id: p.entity_id, name: p.name, price: pricesOf(p, kind)[index] ?? null, sales: salesOf(p, kind)[index] }));
  const size = (s: (typeof rows)[number]['sales']) => (s === '<5' ? 1 : (s ?? -1));
  rows.sort((a, b) => (by === 'price' ? (b.price ?? -1) - (a.price ?? -1) : by === 'sales' ? size(b.sales) - size(a.sales) : 0) || a.name.localeCompare(b.name, lang));
  const Head = ({ of, children }: { of: By; children: string }) => (
    <th scope="col" aria-sort={by === of ? (of === 'name' ? 'ascending' : 'descending') : undefined}>
      <button type="button" onClick={() => setBy(of)}>
        {children}
        {by === of && <span aria-hidden="true">{of === 'name' ? ' ▲' : ' ▼'}</span>}
      </button>
    </th>
  );
  return (
    <>
      <div className={css.controls}>
        <KindSwitch kind={kind} />
        <p className={css.names}>{property.years[index]}</p>
      </div>
      <div className={css.table} tabIndex={0} role="group" aria-label={t('market.view.places')}>
        <table>
          <thead>
            <tr>
              {Head({ of: 'name', children: t('market.place') })}
              {Head({ of: 'price', children: t(`market.unit.${kind}`) })}
              {Head({ of: 'sales', children: t('market.salesHead') })}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} aria-current={r.id === place || undefined}>
                <th scope="row"><button type="button" onClick={() => choose({ place: r.id === place ? null : r.id })}>{r.name}</button></th>
                <td>{about(r.price, r.sales, num)}</td>
                <td>{sold(r.sales)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={css.means}>{t('market.roughSign')}</p>
    </>
  );
}
