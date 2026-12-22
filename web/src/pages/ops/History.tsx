// For operators: how the downloads of history go. What is not finished on top, a card per source with a
// bar and a strip of years per product; below it what nobody can count, and all that is finished.
import { type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { EVERY, type HistoryDownload, useOpsHistory } from '../../api/queries';
import own from '../../components/ops/history.module.css';
import ops from '../../components/ops/ops.module.css';
import { OpsTabs } from '../../components/ops/parts';
import { YearStrip } from '../../components/ops/YearStrip';
import { Answer, Stale } from '../../components/states';
import { formatAge, formatLocalDay, formatNumber, formatTime, plainCode } from '../../format';
import css from '../page.module.css';

/** The supervisor writes its record every minute; three minutes without it is a problem itself. */
const RECORD_STALE_S = 180;
const KINDS = ['here', 'missing', 'open', 'empty'] as const;

/** The names of the downloads and sources in plain words; a new one is shown by its command until it has one. */
function useNames() {
  const { t } = useTranslation();
  return {
    what: (d: { job: string; command: string }) => t(`ops.history.what.${d.job}`, { defaultValue: d.command }),
    source: (code: string) => t(`ops.history.source.${code}`, { defaultValue: plainCode(code) }),
  };
}

export function OpsHistory() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const history = useOpsHistory();
  const names = useNames();
  const n = (value: number) => formatNumber(value, lang, 0);

  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: history.dataUpdatedAt, every: EVERY.history, fetching: history.isFetching }} />
      <Answer query={history}>
        {(data) => {
          const all = data.downloads;
          const unfinished = all.filter((d) => d.group === 'unfinished');
          const unknown = all.filter((d) => d.group === 'unknown');
          const finished = all.filter((d) => d.group === 'finished');
          const sources = [...new Set(unfinished.map((d) => d.source))];
          const missing = unfinished.reduce((sum, d) => sum + (d.parts?.missing ?? 0), 0);
          const planned = all.reduce((sum, d) => sum + (d.parts?.total ?? 0), 0);
          const working = unfinished.filter((d) => d.activity === 'working');
          const stuck = unfinished.filter((d) => d.stuck);
          const named = (list: HistoryDownload[]) => list.map((d) => `${names.source(d.source)}: ${names.what(d)}`).join('; ');
          return (
            <>
              {data.age_s != null && data.age_s > RECORD_STALE_S && <Stale ageS={data.age_s} />}
              <section className={css.section}>
                <h2>{t('ops.history.title')}</h2>
                <p className={css.hint} style={{ marginBottom: 18 }}>
                  {t('ops.history.lead')}
                </p>
                <div className={css.card}>
                  <dl className={ops.flowFacts} style={{ marginBottom: 0 }}>
                    <Fact name={t('ops.history.fact.sources')} value={n(sources.length)}>
                      {t('ops.history.fact.ofSources', { count: new Set(all.map((d) => d.source)).size })}
                    </Fact>
                    <Fact name={t('ops.history.fact.missing')} value={n(missing)}>
                      {t('ops.history.fact.ofParts', { total: n(planned) })}
                    </Fact>
                    <Fact name={t('ops.history.fact.working')} value={n(working.length)}>
                      {named(working)}
                    </Fact>
                    <Fact name={t('ops.history.fact.stuck')} value={n(stuck.length)} bad={stuck.length > 0}>
                      {stuck.length > 0 ? named(stuck) : t('ops.history.fact.noStuck')}
                    </Fact>
                  </dl>
                </div>
              </section>

              <section className={css.section}>
                <h2>{t('ops.history.unfinished')}</h2>
                {sources.length === 0 ? (
                  <p className={css.hint}>{t('ops.history.allDone')}</p>
                ) : (
                  <>
                    <ul className={own.legend}>
                      {KINDS.map((kind) => (
                        <li key={kind}>
                          <b data-kind={kind} aria-hidden="true" />
                          {t(`ops.history.kind.${kind}`)}
                        </li>
                      ))}
                    </ul>
                    <div className={own.sources}>
                      {sources.map((source) => {
                        const mine = unfinished.filter((d) => d.source === source);
                        const left = mine.reduce((sum, d) => sum + (d.parts?.missing ?? 0), 0);
                        const uncounted = mine.some((d) => !d.parts);
                        return (
                          <article key={source} className={own.source} aria-label={names.source(source)}>
                            <h3>{names.source(source)}</h3>
                            <p>
                              {t('ops.history.ofProducts', { left: mine.length, count: all.filter((d) => d.source === source).length })}
                              {left > 0 && `; ${t('ops.history.partsMissing', { n: n(left) })}`}
                              {uncounted && `; ${t('ops.history.uncounted')}`}
                            </p>
                            {mine.map((d) => (
                              <Product key={d.command} d={d} all={all} now={data.now} />
                            ))}
                          </article>
                        );
                      })}
                    </div>
                  </>
                )}
              </section>

              {unknown.length > 0 && (
                <section className={css.section}>
                  <h2>{t('ops.history.unknown')}</h2>
                  <p className={`${css.hint} ${own.lead}`}>{t('ops.history.unknownLead')}</p>
                  <div className={css.scroll}>
                    <table className={`${css.table} ${ops.table}`}>
                      <thead>
                        <tr>
                          <th>{t('series.source')}</th>
                          <th>{t('ops.history.product')}</th>
                          <th>{t('ops.history.lastRun')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {unknown.map((d) => (
                          <tr key={d.command}>
                            <td>{names.source(d.source)}</td>
                            <td title={d.command}>{names.what(d)}</td>
                            <td className={ops.short}>{d.last_run ? formatTime(d.last_run * 1000, lang) : t('ops.history.notRecorded')}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

              <section className={css.section}>
                <h2>{t('ops.history.finished')}</h2>
                <p className={`${css.hint} ${own.lead}`}>{t('ops.history.finishedLead')}</p>
                <div className={css.scroll}>
                  <table className={`${css.table} ${ops.table}`}>
                    <thead>
                      <tr>
                        <th>{t('series.source')}</th>
                        <th>{t('ops.history.product')}</th>
                        <th>{t('ops.history.years')}</th>
                        <th className={css.num}>{t('ops.history.here')}</th>
                        <th className={css.num}>{t('ops.history.nothing')}</th>
                        <th>{t('ops.history.openAsOf')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {finished.map((d) => (
                        <tr key={d.command}>
                          <td>{names.source(d.source)}</td>
                          <td title={d.command}>
                            {names.what(d)}
                            {d.failed && (
                              <span className={css.sub}>{t('ops.history.endedBadly', { error: d.last_error ?? '–' })}</span>
                            )}
                          </td>
                          <td className={ops.short}>{d.years.length > 0 ? span(d.years[0]!.year, d.years.at(-1)!.year) : '–'}</td>
                          <td className={css.num}>{n(d.parts?.here ?? 0)}</td>
                          <td className={css.num}>{d.parts?.empty ? n(d.parts.empty) : ''}</td>
                          <td className={ops.short}>
                            {d.parts?.as_of != null && formatLocalDay(d.parts.as_of * 1000, lang)}
                            {!!d.parts?.open && <span className={css.sub}>{t('ops.history.notYet', { count: d.parts.open })}</span>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
              <p className={`${css.hint} ${own.foot}`}>
                {t('ops.history.limit')}
                {data.planned_at != null && ` ${t('ops.history.counted', { time: formatTime(data.planned_at * 1000, lang) })}`}
              </p>
            </>
          );
        }}
      </Answer>
    </>
  );
}

const span = (from: number, to: number) => (from === to ? String(from) : `${from}–${to}`);

function Fact({ name, value, bad, children }: { name: string; value: string; bad?: boolean; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd className={bad ? own.stuck : undefined}>
        {value}
        <small>{children}</small>
      </dd>
    </div>
  );
}

function Product({ d, all, now }: { d: HistoryDownload; all: HistoryDownload[]; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const names = useNames();
  const n = (value: number) => formatNumber(value, lang, 0);
  const p = d.parts;
  const settled = p ? p.here + p.empty : 0;
  return (
    <div className={own.product}>
      <div className={own.head}>
        <h4>{names.what(d)}</h4>
        {p && (
          <span>
            <b>{t('ops.history.missingOf', { missing: n(p.missing), total: n(p.total) })}</b>
            {` (${t('ops.history.done', { share: formatNumber(Math.floor((1000 * settled) / Math.max(1, p.total - p.open)) / 10, lang, 1) })})`}
          </span>
        )}
      </div>
      <Does d={d} all={all} now={now} />
      {p && (
        <div className={own.bar} role="img" aria-label={KINDS.filter((k) => p[k] > 0).map((k) => `${t(`ops.history.kind.${k}`)}: ${n(p[k])}`).join(', ')}>
          {KINDS.map((k) => p[k] > 0 && <b key={k} data-kind={k} style={{ flexGrow: p[k] }} />)}
        </div>
      )}
      {d.years.length > 0 && <YearStrip years={d.years} label={names.what(d)} />}
      {p != null && p.undated > 0 && <p className={own.facts}>{t('ops.history.undated', { n: n(p.undated) })}</p>}
      <Pace d={d} now={now} />
      {d.plan_error && <p className={own.error}>{t('ops.history.planError', { error: d.plan_error })}</p>}
      {d.last_error && <p className={own.error}>{t('ops.history.lastError', { error: d.last_error })}</p>}
      <span className={own.command}>{d.command}</span>
    </div>
  );
}

/** What it does now, in a sentence: why it waits, for whom, until when. */
function Does({ d, all, now }: { d: HistoryDownload; all: HistoryDownload[]; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const names = useNames();
  const at = (s: number) => formatTime(s * 1000, lang);
  const before = all.find((o) => o.job === d.behind);
  const parts: string[] = [];
  const does = d.activity ?? 'idle';
  parts.push(t(`ops.history.does.${does}`));
  if (before) parts.push(t('ops.history.behind', { name: before.source === d.source ? names.what(before) : `${names.source(before.source)}: ${names.what(before)}` }));
  if (does === 'provider' && d.why) parts.push(t(`ops.history.why.${d.why}`, { defaultValue: d.why }));
  if (d.since != null) parts.push(t('ops.history.since', { time: at(d.since) }));
  if (d.until != null && d.until > now) parts.push(t('ops.history.nextTry', { time: at(d.until) }));
  return (
    <p className={own.does} data-does={does} data-stuck={d.stuck || undefined}>
      <span>
        {d.stuck && <strong>{`${t('ops.history.stuck')}: `}</strong>}
        {parts.join(', ')}
      </span>
    </p>
  );
}

/** When it last got further, how fast it goes and when it would end: only what was measured. */
function Pace({ d, now }: { d: HistoryDownload; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const told: string[] = [];
  if (d.last_part != null) told.push(t('ops.history.lastPart', { age: formatAge(Math.max(0, now - d.last_part), lang) }));
  const speeds = [
    d.per_hour_lately != null && t('ops.history.lately', { n: formatNumber(d.per_hour_lately, lang, 1) }),
    d.per_hour_day != null && t('ops.history.overDay', { n: formatNumber(d.per_hour_day, lang, 1) }),
  ].filter(Boolean);
  if (speeds.length > 0) told.push(t('ops.history.speed', { list: speeds.join(', ') }));
  if (d.ends_from != null && d.ends_to != null) {
    const [from, to] = [formatLocalDay(d.ends_from * 1000, lang), formatLocalDay(d.ends_to * 1000, lang)];
    told.push(from === to ? t('ops.history.ends', { day: from }) : t('ops.history.endsBetween', { from, to }));
  }
  return told.length > 0 ? <p className={own.facts}>{told.join(' ')}</p> : null;
}
