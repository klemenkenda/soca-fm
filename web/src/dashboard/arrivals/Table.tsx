// The same sources as a table, the newest first; the filters and the choice are those of the line above.
import { useEffect, useRef, useState, type CSSProperties } from 'react';

import { colourOf, familyOf } from '../../components/catalogue/fields';
import { formatLocalDay } from '../../format';
import css from './arrivals.module.css';
import { Dashboards, Forecasts, Name } from './Card';
import { fits, pick, useCame, useChosen } from './data';
import { pace } from './scale';
import { useWords } from './words';

const FIRST = 12;

export function Table({ items, now }: { items: Parameters<typeof useCame>[0]; now: number }) {
  const { t, lang, momentIn, full, amount, reach, num } = useWords();
  const chosen = useChosen();
  const { came } = useCame(items);
  const [sort, setSort] = useState<'newest' | 'oldest' | 'name'>('newest');
  const [all, setAll] = useState(false);
  const moment = momentIn(came[0]?.at ?? now, now);
  const { fresh } = pace(now - (came[0]?.at ?? now));
  const at = (added: string | null | undefined) => (added ? Date.parse(added) : -Infinity);
  const rows = items
    .filter((s) => fits(s, chosen))
    .sort((a, b) => (sort === 'name' ? a.title.localeCompare(b.title, lang) : (at(b.added_at) - at(a.added_at) || 0) * (sort === 'newest' ? 1 : -1)));
  // one chosen on the line is among the rows shown
  const short = rows.slice(0, FIRST);
  const picked = rows.find((s) => s.name === chosen.source);
  const visible = all ? rows : picked && !short.includes(picked) ? [picked, ...short] : short;
  const table = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // within the table only: the page itself stays where the reader is
    const box = table.current;
    const row = box?.querySelector<HTMLElement>('tr[aria-current]');
    if (box && row && box.scrollHeight > box.clientHeight) box.scrollTop = row.offsetTop - 60;
  }, [chosen.source, all]);
  return (
    <div ref={table} className={css.table}>
      <table>
        <thead>
          <tr>
            <th aria-sort={sort === 'newest' ? 'descending' : sort === 'oldest' ? 'ascending' : undefined}>
              <button type="button" onClick={() => setSort(sort === 'newest' ? 'oldest' : 'newest')}>
                {t('arrivals.added')} {sort === 'oldest' ? '↑' : sort === 'newest' ? '↓' : ''}
              </button>
            </th>
            <th aria-sort={sort === 'name' ? 'ascending' : undefined}>
              <button type="button" onClick={() => setSort('name')}>
                {t('arrivals.source')} {sort === 'name' ? '↑' : ''}
              </button>
            </th>
            <th>{t('arrivals.amount')}</th>
            <th>{t('arrivals.reaches')}</th>
            <th>{t('arrivals.forecasts')}</th>
            <th>{t('arrivals.dashboards')}</th>
          </tr>
        </thead>
        <tbody>
          {visible.map((s) => (
            <tr key={s.name} aria-current={s.name === chosen.source || undefined} style={{ '--c': colourOf(familyOf(s.domain)) } as CSSProperties}>
              <td>
                {s.added_at ? (
                  <button type="button" className={css.link} title={`${full(at(s.added_at))}. ${t('arrivals.show')}`} onClick={() => pick(s.name, at(s.added_at))}>
                    <time dateTime={s.added_at}>{moment(at(s.added_at))}</time>
                  </button>
                ) : (
                  t('arrivals.unknown')
                )}
                {at(s.added_at) > now - fresh && <span className={css.new}>{t('arrivals.isNew')}</span>}
              </td>
              <td>
                <i className={css.dot} />
                <strong>
                  <Name source={s} />
                </strong>
                {s.brings && <span>{s.brings}</span>}
                <small>{s.publisher}</small>
              </td>
              <td data-label={amount(s) ? t('arrivals.amount') : undefined}>{amount(s)}</td>
              <td data-label={s.first_ts || s.last_ts ? t('arrivals.reaches') : undefined}>
                {s.first_ts && <span>{t('arrivals.since', { day: formatLocalDay(s.first_ts, lang) })}</span>}
                <span>{reach(s, now)}</span>
              </td>
              <td data-label={s.forecasts?.length ? t('arrivals.forecasts') : undefined}>
                <Forecasts of={s} />
              </td>
              <td data-label={s.dashboards?.length ? t('arrivals.dashboards') : undefined}>
                <Dashboards of={s} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p>{t('arrivals.nothing')}</p>}
      {rows.length > FIRST && (
        <button type="button" className={css.more} onClick={() => setAll(!all)}>
          {all ? t('arrivals.fewer') : t('arrivals.more', { n: num(rows.length) })}
        </button>
      )}
    </div>
  );
}
