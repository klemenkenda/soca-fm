// For operators: which data are missing (D-204). A row per source, what is live first; a row opens to its places,
// and a cell to the smaller units in it.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { EVERY, type MissingSpan, useOpsMissing } from '../../api/queries';
import css from '../../components/ops/missing.module.css';
import { MissingHours } from '../../components/ops/MissingHours';
import { Axis, MissingRow, useSourceName } from '../../components/ops/MissingRows';
import { LEVELS } from '../../components/ops/MissingStrip';
import { OpsTabs } from '../../components/ops/parts';
import { SilentStations } from '../../components/ops/SilentStations';
import { Answer } from '../../components/states';
import { ageSeconds, formatAge, formatLocalDay } from '../../format';
import { useNow } from '../../hooks';
import page from '../page.module.css';

type Shown = MissingSpan | 'day';
const SPANS: Shown[] = ['day', 'month', 'year', 'all'];

export function OpsMissingPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [span, setSpan] = useState<Shown>('month');
  const [open, setOpen] = useState<string>();
  const missing = useOpsMissing(span === 'day' ? 'month' : span);
  const nameOf = useSourceName();
  const now = useNow(60_000);
  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: missing.dataUpdatedAt, every: EVERY.missing, fetching: missing.isFetching }} />
      <Answer query={missing}>
        {(data) => {
          const judged = data.rows.filter((r) => r.due > 0 || r.fetching);
          const fresh = data.rows.filter((r) => r.due === 0 && r.live && !r.fetching);
          const complete = judged.filter((r) => r.complete);
          const parts = (['live', 'coming', 'archives'] as const).map((part) => ({ part, rows: judged.filter((r) => !r.complete && part === (r.fetching ? 'coming' : r.live ? 'live' : 'archives')) }));
          return (
            <div className={css.root}>
              <div>
                <h2>{t('opsMissing.title')}</h2>
                <p className={page.hint}>{t('opsMissing.lead')}</p>
              </div>
              <SilentStations />
              <div className={css.bar}>
                <div className={css.segment} role="group" aria-label={t('opsMissing.span.label')}>
                  {SPANS.map((s) => (
                    <button key={s} type="button" aria-pressed={s === span} onClick={() => setSpan(s)}>
                      {t(`opsMissing.span.${s}`)}
                    </button>
                  ))}
                </div>
                <span>
                  {span !== 'day' && t(`opsMissing.each.${data.unit}`)}{' '}
                  {data.counted_at && t('opsMissing.counted', { age: formatAge(ageSeconds(data.counted_at, now), lang) })}
                </span>
              </div>
              {data.counted_at == null ? (
                <p>{t('opsMissing.notYet')}</p>
              ) : span === 'day' ? (
                <MissingHours />
              ) : (
                <>
                  <ul className={css.legend}>
                    {LEVELS.map((level) => (
                      <li key={level}><i data-m={level} aria-hidden="true" />{t(`opsMissing.level.${level}`)}</li>
                    ))}
                    <li><i data-m="p1" data-whole aria-hidden="true" />{t(`opsMissing.mark.${data.unit === 'day' || data.unit === 'week' ? 'day' : 'month'}`)}</li>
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
                        return <MissingRow key={`${data.span}:${id}`} row={r} name={nameOf(r)} starts={data.starts} unit={data.unit} open={open === id} onToggle={() => setOpen(open === id ? undefined : id)} />;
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
                      <p>{fresh.map((r) => `${nameOf(r)} (${t('opsMissing.since', { day: r.first ? formatLocalDay(r.first, lang) : '' })})`).join(', ')}</p>
                    </details>
                  )}
                  {data.irregular.length > 0 && (
                    <details className={`${css.card} ${css.fold}`}>
                      <summary>{t('opsMissing.irregular')}</summary>
                      <p>{t('opsMissing.irregularLead')} {data.irregular.map((r) => `${nameOf(r)}: ${r.last ? formatLocalDay(r.last, lang) : ''}`).join('; ')}</p>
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
