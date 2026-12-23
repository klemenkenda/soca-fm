// For operators: which data are missing (D-204). A row per source, what is live first; a row opens to its places,
// and a cell to the smaller units in it.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { EVERY, type MissingSpan, type MissingUnit, type OpsMissingRow, useOpsMissing, useOpsMissingOf } from '../../api/queries';
import css from '../../components/ops/missing.module.css';
import { type Cell, LEVELS, type Level, MissingStrip, cellName, levelOf, shareText } from '../../components/ops/MissingStrip';
import { OpsTabs } from '../../components/ops/parts';
import { Answer } from '../../components/states';
import { ageSeconds, formatAge, formatLocalDay, formatNumber, locale, plainCode } from '../../format';
import i18n from '../../i18n';
import en from '../../i18n/locales/missing/en.json';
import sl from '../../i18n/locales/missing/sl.json';
import { useNow } from '../../hooks';
import page from '../page.module.css';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { opsMissing: words }, true, false);

const SPANS: MissingSpan[] = ['month', 'year', 'all'];
const NEARER: Partial<Record<MissingUnit, MissingUnit>> = { year: 'month', month: 'day', week: 'day' };
/** Days are kept for so long; before that a month is the smallest unit. */
const DAYS_KEPT = 400;

/** The day after the last one of a cell. */
export function endOf(start: string, unit: MissingUnit): string {
  const d = new Date(`${start}T00:00:00Z`);
  if (unit === 'year') d.setUTCFullYear(d.getUTCFullYear() + 1);
  else if (unit === 'month') d.setUTCMonth(d.getUTCMonth() + 1);
  else d.setUTCDate(d.getUTCDate() + (unit === 'week' ? 7 : 1));
  return d.toISOString().slice(0, 10);
}

function useSourceName() {
  const { t } = useTranslation();
  // one that has no name yet is told by its code: the titles of the registry are long and in one language
  return (r: { source: string; feed: string }) =>
    t(`opsMissing.source.${r.source}${r.feed && `.${r.feed}`}`, { defaultValue: plainCode(r.feed ? `${r.source}: ${r.feed}` : r.source) });
}

export function OpsMissingPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [span, setSpan] = useState<MissingSpan>('month');
  const [open, setOpen] = useState<string>();
  const missing = useOpsMissing(span);
  const nameOf = useSourceName();
  const now = useNow(60_000);
  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: missing.dataUpdatedAt, every: EVERY.missing, fetching: missing.isFetching }} />
      <Answer query={missing}>
        {(data) => {
          const judged = data.rows.filter((r) => r.due > 0);
          const fresh = data.rows.filter((r) => r.due === 0 && r.live);
          const complete = judged.filter((r) => r.complete);
          const parts = (['live', 'archives'] as const).map((part) => ({ part, rows: judged.filter((r) => !r.complete && r.live === (part === 'live')) }));
          return (
            <div className={css.root}>
              <div>
                <h2>{t('opsMissing.title')}</h2>
                <p className={page.hint}>{t('opsMissing.lead')}</p>
              </div>
              <div className={css.bar}>
                <div className={css.segment} role="group" aria-label={t('opsMissing.span.label')}>
                  {SPANS.map((s) => (
                    <button key={s} type="button" aria-pressed={s === span} onClick={() => setSpan(s)}>
                      {t(`opsMissing.span.${s}`)}
                    </button>
                  ))}
                </div>
                <span>
                  {t(`opsMissing.each.${data.unit}`)}{' '}
                  {data.counted_at && t('opsMissing.counted', { age: formatAge(ageSeconds(data.counted_at, now), lang) })}
                </span>
              </div>
              {data.counted_at == null ? (
                <p>{t('opsMissing.notYet')}</p>
              ) : (
                <>
                  <ul className={css.legend}>
                    {LEVELS.map((level) => (
                      <li key={level}><i data-m={level} aria-hidden="true" />{t(`opsMissing.level.${level}`)}</li>
                    ))}
                    {data.unit !== 'day' && (
                      <li><i data-m="p1" data-whole aria-hidden="true" />{t(`opsMissing.mark.${data.unit === 'week' ? 'day' : 'month'}`)}</li>
                    )}
                    <li><i data-m="ok" data-fewer aria-hidden="true" />{t('opsMissing.fewer')}</li>
                  </ul>
                  {parts.every((p) => p.rows.length === 0) && <p>{t('opsMissing.allWell')}</p>}
                  {parts.map(({ part, rows }) => rows.length > 0 && (
                    <section key={part} className={css.card} aria-label={t(`opsMissing.${part}`)}>
                      <h2>{t(`opsMissing.${part}`)}</h2>
                      <Axis starts={data.starts} unit={data.unit} />
                      {rows.map((r) => {
                        const id = `${r.source}:${r.feed}`;
                        // a cell chosen in one span is none of another
                        return <Source key={`${data.span}:${id}`} row={r} name={nameOf(r)} starts={data.starts} unit={data.unit} open={open === id} onToggle={() => setOpen(open === id ? undefined : id)} />;
                      })}
                    </section>
                  ))}
                  {complete.length > 0 && (
                    <details className={`${css.card} ${css.fold}`}>
                      <summary>{t('opsMissing.complete', { count: complete.length })}</summary>
                      <p>{complete.map(nameOf).join(', ')}</p>
                    </details>
                  )}
                  {fresh.length > 0 && (
                    <details className={`${css.card} ${css.fold}`}>
                      <summary>{t('opsMissing.tooNew')}</summary>
                      <p>{fresh.map((r) => `${nameOf(r)} (${t('opsMissing.since', { day: formatLocalDay(r.first, lang) })})`).join(', ')}</p>
                    </details>
                  )}
                  {data.irregular.length > 0 && (
                    <details className={`${css.card} ${css.fold}`}>
                      <summary>{t('opsMissing.irregular')}</summary>
                      <p>{t('opsMissing.irregularLead')} {data.irregular.map((r) => `${nameOf(r)}: ${formatLocalDay(r.last, lang)}`).join('; ')}</p>
                    </details>
                  )}
                </>
              )}
            </div>
          );
        }}
      </Answer>
    </>
  );
}

function Axis({ starts, unit }: { starts: string[]; unit: MissingUnit }) {
  const { i18n } = useTranslation();
  const picks = [...new Set([0, 0.25, 0.5, 0.75, 1].map((x) => Math.round(x * (starts.length - 1))))];
  const short = (s: string) =>
    unit === 'year' ? s.slice(0, 4)
      : new Intl.DateTimeFormat(locale(i18n.language), { month: 'short', timeZone: 'UTC', ...(unit === 'day' ? { day: 'numeric' } : { year: 'numeric' }) }).format(new Date(s));
  return (
    <div className={css.row} data-sub aria-hidden="true">
      <span />
      <div className={`${css.axis} ${css.strip}`}>{picks.map((i) => <span key={i}>{short(starts[i]!)}</span>)}</div>
    </div>
  );
}

function Share({ missing, due, children }: { missing: number; due: number; children?: React.ReactNode }) {
  const { t, i18n } = useTranslation();
  return (
    <span className={css.told}>
      {due > 0 && t('opsMissing.share', { share: shareText(missing, due, i18n.language, t('opsMissing.under1')) })}
      {children && <small>{children}</small>}
    </span>
  );
}

function Source({ row, name, starts, unit, open, onToggle }: {
  row: OpsMissingRow; name: string; starts: string[]; unit: MissingUnit; open: boolean; onToggle: () => void;
}) {
  const { t } = useTranslation();
  const [cell, setCell] = useState<string>();
  const short = Math.max(0, ...row.cells.map((c) => c.short));
  const toggle = () => {
    setCell(undefined);
    onToggle();
  };
  const nearer = (start: string) => {
    if (!NEARER[unit]) return;
    setCell(start);
    if (!open) onToggle();
  };
  return (
    <>
      <div className={css.row}>
        <button type="button" className={css.name} aria-expanded={open} onClick={toggle} title={t(open ? 'opsMissing.close' : 'opsMissing.open', { name })}>
          {name}
        </button>
        <MissingStrip starts={starts} cells={row.cells} unit={unit} label={name} onNearer={NEARER[unit] ? nearer : undefined} />
        <Share missing={row.missing} due={row.due}>{short > 0 && t('opsMissing.series', { count: short })}</Share>
      </div>
      {open && <Inside key={`${unit}:${cell}`} row={row} name={name} starts={starts} unit={unit} cell={cell} onBack={() => setCell(undefined)} />}
    </>
  );
}

/** A place without a gap in a cell: nothing is missing, unless nothing of the source was due then. */
function gapless(cells: Cell[], start: string): Level {
  const level = levelOf(cells.find((c) => c.start === start));
  return level === 'wait' || level === 'off' ? level : 'ok';
}

/** The places of a source; with a cell chosen only that one, in its smaller units. */
function Inside({ row, name, starts, unit, cell, onBack }: {
  row: OpsMissingRow; name: string; starts: string[]; unit: MissingUnit; cell?: string; onBack: () => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow(60_000);
  const until = endOf(cell ?? starts.at(-1)!, unit);
  const old = cell != null && ageSeconds(cell, now) > DAYS_KEPT * 86400;
  const smaller = cell == null ? unit : old ? 'month' : NEARER[unit]!;
  const detail = useOpsMissingOf(row.source, row.feed, smaller, cell ?? starts[0]!, until);
  const time = (h: number) => (h < 72 ? t('opsMissing.hours', { n: formatNumber(h, lang, 0) }) : t('opsMissing.days', { n: formatNumber(h / 24, lang, 0) }));
  return (
    <div className={css.inside}>
      {row.delay_h != null && row.delay_from && <p className={css.note}>{t(`opsMissing.delay.${row.delay_from}`, { time: time(row.delay_h) })}</p>}
      {cell && (
        <p className={css.note}>
          <b>{cellName(cell, unit, lang)}.</b> {t(`opsMissing.each.${smaller}`)}{' '}
          <button type="button" onClick={onBack}>{t('opsMissing.back')}</button>
        </p>
      )}
      <Answer query={detail}>
        {(data) => (
          <>
            {cell && (
              <>
                <Axis starts={data.starts} unit={data.unit} />
                <div className={css.row} data-sub>
                  <span className={css.place}>{name}</span>
                  <MissingStrip starts={data.starts} cells={data.cells} unit={data.unit} label={name} />
                </div>
              </>
            )}
            <p className={css.note}>
              {data.n_places === 0 ? t('opsMissing.noPlaces')
                : data.n_places > data.places.length ? t('opsMissing.places', { shown: data.places.length, all: formatNumber(data.n_places, lang, 0) })
                  : t('opsMissing.placesAll', { count: data.n_places })}
            </p>
            {data.places.map((p) => (
              <div key={p.place ?? p.name} className={css.row} data-sub>
                <span className={css.place}>{p.place == null ? p.name : <Link to={`/entities/${p.place}`}>{p.name}</Link>}</span>
                <MissingStrip starts={data.starts} cells={p.cells} unit={data.unit} label={p.name} single absent={(start) => gapless(data.cells, start)} />
                <span className={css.told}><small>{t('opsMissing.series', { count: p.series })}</small></span>
              </div>
            ))}
          </>
        )}
      </Answer>
    </div>
  );
}
