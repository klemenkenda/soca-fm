// What an answer is made of, drawn by us from data: links, a chart, a table, and how it was computed. Nothing here is
// markup of the model.
import { lazy, Suspense, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { formatLocalDay, formatNumber, formatUnit } from '../../format';
import { Loading } from '../states';
import words from '../../i18n/locales/chat/en.json';
import css from './chat.module.css';
import type { Block, ChartSeries, Method, Table } from './types';

const HOW = new Set(Object.keys(words.method));
const TimeChart = lazy(() => import('../TimeChart'));

export function BlockView({ block: b }: { block: Block }): ReactNode {
  switch (b.type) {
    case 'links':
      return (
        <ul className={css.links}>
          {/* a path of this site only: never another address */}
          {b.items.filter((l) => /^\/(?!\/)/.test(l.path)).map((l) => (
            <li key={l.path}>
              <Link to={l.path}>{l.title}</Link>
              {l.note && <small>{l.note}</small>}
            </li>
          ))}
        </ul>
      );
    case 'chart':
      // one below the other, each with its own unit: never two axes in one picture
      return b.series.map((s) => (b.kind === 'bars' ? <Bars key={s.name} s={s} range={b.category === 'range'} shorten={b.category === 'month' || b.category === 'weekday' || b.category === 'each_month'} /> : <Line key={s.name} s={s} />));
    case 'table':
      return b.rows.length > 0 ? <Rows t={b} /> : null;
    case 'method':
      return <How m={b} />;
  }
}

function Caption({ s }: { s: ChartSeries }) {
  const unit = formatUnit(s.unit);
  return <figcaption>{s.series_id != null ? <Link to={`/series/${s.series_id}`}>{s.name}</Link> : s.name}{unit && <small> {unit}</small>}</figcaption>;
}

function Line({ s }: { s: ChartSeries }) {
  const { i18n } = useTranslation();
  const known = s.points.filter((p) => p[1] != null);
  if (known.length === 0) return null;
  if (known.length === 1) // no line goes through one value
    return <figure className={css.figure}><Caption s={{ ...s, unit: null }} /><b>{formatNumber(known[0]![1]!, i18n.language, 1)} {formatUnit(s.unit)}</b> <small>{formatLocalDay(known[0]![0], i18n.language)}</small></figure>;
  return (
    <figure className={css.figure}>
      <Caption s={s} />
      <Suspense fallback={<Loading />}>
        <TimeChart ts={s.points.map((p) => p[0])} value={s.points.map((p) => p[1])} unit={formatUnit(s.unit)} localDay={false} lang={i18n.language} label={s.name} />
      </Suspense>
    </figure>
  );
}

const TALL = 130;
/** "januar 2026" is "jan 2026", "ponedeljek" is "pon": the whole name is in the title of the bar. */
const short = (name: string) => name.replace(/^(\p{L}{3})\p{L}+/u, '$1');

/** Below a bar of a range stands where it begins: "-25 – -20" is "-25". The bar's title has both ends. */
const begins = (name: string) => name.split(' – ')[0]!;

function Bars({ s, shorten, range }: { s: ChartSeries; shorten: boolean; range: boolean }) {
  const { t, i18n } = useTranslation();
  const known = s.points.map((p) => p[1]).filter((v): v is number => v != null);
  if (known.length === 0) return null;
  const [low, high] = [Math.min(0, ...known), Math.max(0, ...known)];
  const reach = high - low || 1;
  const y = (v: number) => ((high - v) / reach) * TALL;
  const say = (v: number | null) => (v == null ? '' : `${formatNumber(v, i18n.language, 1)} ${formatUnit(s.unit)}`);
  const few = new Set(s.few_values);
  const ranked = s.points.filter(([name]) => !few.has(name)).map((p) => p[1]).filter((v): v is number => v != null);
  const most = ranked.length > 0 ? Math.max(...ranked) : null;
  // where there are many bars their names thin out, longer names more
  const fit = s.points.length > 12 && s.points.some(([name]) => name.length > 2) ? 5 : 12;
  const labels = s.points.map(([name]) => (range ? begins(name) : shorten ? short(name) : name));
  const every = range ? Math.ceil((s.points.length * (Math.max(...labels.map((l) => l.length)) + 1)) / 50) : Math.ceil(s.points.length / fit);
  return (
    <figure className={css.figure}>
      <Caption s={s} />
      <ol className={css.bars} data-many={s.points.length > 24 || undefined}>
        {s.points.map(([name, v], i) => (
          <li key={name} title={`${name}: ${say(v)}`} data-most={(v != null && v === most && !few.has(name)) || undefined} data-few={few.has(name) || undefined}>
            <span className={css.column} style={{ height: TALL + 18 }}>
              {v != null && <i style={{ top: 18 + y(Math.max(v, 0)), height: Math.max(1, Math.abs(y(v) - y(0))) }}>{v === most && !few.has(name) && <b>{formatNumber(v, i18n.language, 1)}</b>}</i>}
            </span>
            <span>{i % every === 0 ? labels[i] : ''}</span>
          </li>
        ))}
      </ol>
      {few.size > 0 && <small>{t('chat.few')}</small>}
    </figure>
  );
}

function Rows({ t: table }: { t: Table }) {
  const { t, i18n } = useTranslation();
  const n = (v: number) => formatNumber(v, i18n.language, 1);
  const numeric = table.columns.map((_, i) => table.rows.some((r) => typeof r[i] === 'number'));
  return (
    <div className={css.scroll} tabIndex={0}>
      <table>
        <thead>
          <tr>{table.columns.map((c, i) => <th key={c.title} scope="col" data-number={numeric[i] || undefined}>{c.title}{c.unit && <small> {formatUnit(c.unit)}</small>}</th>)}</tr>
        </thead>
        <tbody>
          {table.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} data-number={numeric[j] || undefined}>{typeof v === 'number' ? n(v) : (v ?? '')}</td>)}</tr>)}
        </tbody>
      </table>
      {!!table.more && <small>{t('chat.more', { n: n(table.more) })}</small>}
    </div>
  );
}

/** Both days are in it: the end the server sends is the first instant that is not. */
function period(from: string | null | undefined, to: string | null | undefined, lang: string): string {
  const days = [from && formatLocalDay(from, lang), to && formatLocalDay(Date.parse(to) - 1, lang)].filter(Boolean);
  return [...new Set(days)].join(' – ');
}

function How({ m }: { m: Method }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  return (
    <section className={css.how} aria-label={t('chat.how')}>
      <h3>{t('chat.how')}</h3>
      <p>{HOW.has(m.how) && t(`chat.method.${m.how as keyof typeof words.method}`)}{m.notes?.map((n) => <strong key={n}> {t(`chat.note.${n}`)}</strong>)}</p>
      {m.items.map((x, i) => (
        <dl key={i}>
          {m.items.length > 1 && x.quantity && <dt className={css.which}>{x.quantity}</dt>}
          <dt>{t('chat.source')}</dt>
          <dd>
            {x.source ? <Link to={`/catalogue/sources/${x.source}`}>{x.title}</Link> : x.title}{x.publisher && `, ${x.publisher}`}
            {x.licence && <>, {x.licence_url && /^https:\/\//.test(x.licence_url) ? <a href={x.licence_url} target="_blank" rel="noreferrer noopener">{t('chat.licence', { name: x.licence })}</a> : t('chat.licence', { name: x.licence })}</>}
          </dd>
          <dt>{t('chat.period')}</dt>
          <dd>{period(x.from, x.to, lang)}</dd>
          <dt>{t('chat.values')}</dt>
          <dd>{formatNumber(x.n, lang, 0)}{!!x.missing && `, ${t('chat.missing', { n: formatNumber(x.missing * 100, lang, 1) })}`}</dd>
        </dl>
      ))}
    </section>
  );
}
