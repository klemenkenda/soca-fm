// For operators: what the scheduler runs, what is wrong, what the loader did, and a job's log.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useOpsIngest, useOpsJobs, useOpsLog } from '../api/queries';
import { Answer, Stale } from '../components/states';
import { Value } from '../components/Value';
import { formatAge, formatNumber, formatTime } from '../format';
import css from './page.module.css';

interface Service { title?: string; group?: string; kind?: string; every?: number; critical?: boolean }
interface Job { state?: string; health?: string; last_ok?: number; fails?: number }
interface Problem { level?: string; title?: string; text?: string; since?: number; job?: string }

/** The supervisor writes its record every minute; three minutes without it is a problem itself. */
const RECORD_STALE_S = 180;

export function Ops() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const jobs = useOpsJobs();
  const ingest = useOpsIngest();
  const [chosen, setChosen] = useState<string>();
  const log = useOpsLog(chosen);

  return (
    <>
      <h1>{t('ops.title')}</h1>
      <Answer query={jobs}>
        {(data) => {
          const services = (data.services ?? {}) as Record<string, Service>;
          const states = (data.jobs ?? {}) as Record<string, Job>;
          const problems = (data.alerts.open ?? []) as Problem[];
          const names = Object.keys(services).sort(
            (a, b) => (services[a]!.group ?? '').localeCompare(services[b]!.group ?? '') || a.localeCompare(b),
          );
          return (
            <>
              {data.age_s != null && data.age_s > RECORD_STALE_S && <Stale ageS={data.age_s} />}
              <div className={css.card}>
                <div className={css.cardHead}>
                  <Value label={t('ops.host')} value={data.free_gb} unit="GB" time={data.now * 1000 - (data.age_s ?? 0) * 1000} maxDigits={0} />
                  <span>{[data.host, data.role].filter(Boolean).join(', ')}</span>
                </div>
              </div>

              <section className={css.section}>
                <h2>{t('ops.problems')}</h2>
                {problems.length === 0 ? (
                  <p className={css.hint}>{t('ops.noProblems')}</p>
                ) : (
                  <ul className={css.problems}>
                    {problems.map((problem, i) => (
                      <li key={`${problem.title}-${i}`} data-level={problem.level}>
                        {problem.title}
                        <small>
                          {problem.text}
                          {problem.since != null && ` (${formatTime(problem.since * 1000, lang)})`}
                        </small>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className={css.section}>
                <h2>{t('ops.jobs')}</h2>
                <div className={css.scroll}>
                  <table className={css.table}>
                    <thead>
                      <tr>
                        <th>{t('ops.job')}</th>
                        <th>{t('ops.state')}</th>
                        <th>{t('ops.health')}</th>
                        <th>{t('ops.lastOk')}</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {names.map((name) => {
                        const job = states[name] ?? {};
                        return (
                          <tr key={name}>
                            <td>
                              <span className={css.key}>{name}</span>
                              <span className={css.sub}>{services[name]!.title}</span>
                            </td>
                            <td>{job.state ? t(`ops.states.${job.state}`, { defaultValue: job.state }) : ''}</td>
                            <td>
                              {job.health && (
                                <span className={css.chip} data-level={job.health}>
                                  {t(`ops.healths.${job.health}`, { defaultValue: job.health })}
                                </span>
                              )}
                            </td>
                            <td>{job.last_ok ? formatAge(data.now - job.last_ok, lang) : ''}</td>
                            <td className={css.num}>
                              <button type="button" className={css.button} aria-pressed={chosen === name} onClick={() => setChosen(name)}>
                                {t('ops.log')}
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          );
        }}
      </Answer>

      {chosen && (
        <section className={css.section}>
          <h2>{t('ops.logOf', { job: chosen })}</h2>
          <Answer query={log} isEmpty={(data) => data.lines.length === 0}>
            {(data) => <pre className={css.log}>{data.lines.join('\n')}</pre>}
          </Answer>
        </section>
      )}

      <section className={css.section}>
        <h2>{t('ops.loader')}</h2>
        <Answer query={ingest}>
          {(data) => (
            <>
              <div className={css.card}>
                <Value label={t('situation.lag')} value={data.loader_lag_s} unit={t('unit.second')} time={data.last_loaded} staleAfterS={300} maxDigits={0} />
              </div>
              <div className={css.group}>
                <h3>{t('ops.lastDay')}</h3>
                <div className={css.scroll}>
                  <table className={css.table}>
                    <thead>
                      <tr>
                        <th>{t('series.source')}</th>
                        <th className={css.num}>{t('ops.files')}</th>
                        <th className={css.num}>{t('ops.rows')}</th>
                        <th className={css.num}>{t('ops.failed')}</th>
                        <th>{t('ops.lastLoaded')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.sources.map((source) => (
                        <tr key={source.source}>
                          <td>{source.source}</td>
                          <td className={css.num}>{formatNumber(source.files, lang)}</td>
                          <td className={css.num}>{formatNumber(source.rows_loaded, lang)}</td>
                          <td className={css.num}>
                            {source.failed > 0 ? (
                              <span className={css.chip} data-level="critical">{formatNumber(source.failed, lang)}</span>
                            ) : (
                              formatNumber(0, lang)
                            )}
                          </td>
                          <td>{source.last_loaded ? formatTime(source.last_loaded, lang) : ''}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
              <div className={css.group}>
                <h3>{t('ops.recentFiles')}</h3>
                <div className={css.scroll}>
                  <table className={css.table}>
                    <thead>
                      <tr>
                        <th>{t('ops.file')}</th>
                        <th>{t('ops.state')}</th>
                        <th className={css.num}>{t('ops.rows')}</th>
                        <th>{t('ops.lastLoaded')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.files.map((file) => (
                        <tr key={file.file_id}>
                          <td>
                            <span className={css.key}>{file.path}</span>
                            {file.error && <span className={css.sub}>{file.error}</span>}
                          </td>
                          <td>
                            <span className={css.chip} data-level={file.status === 'failed' ? 'critical' : undefined}>
                              {t(`ops.fileStates.${file.status}`, { defaultValue: file.status })}
                            </span>
                          </td>
                          <td className={css.num}>{file.rows_loaded == null ? '' : formatNumber(file.rows_loaded, lang)}</td>
                          <td>{formatTime(file.loaded_at, lang)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </Answer>
      </section>
    </>
  );
}
