// For operators: the jobs the scheduler runs on this machine, their downloads, and a job's log.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { EVERY, useOpsJobs, useOpsLog } from '../../api/queries';
import { OpsTabs } from '../../components/ops/parts';
import { Answer, Stale } from '../../components/states';
import { Value } from '../../components/Value';
import { formatAge, formatNumber, formatTime } from '../../format';
import css from '../page.module.css';

interface Service { title?: string; group?: string; kind?: string; every?: number; critical?: boolean }
interface Job { state?: string; health?: string; last_ok?: number; fails?: number }
interface Problem { level?: string; title?: string; text?: string; since?: number; job?: string }
interface Download { job?: string; state?: string; lane?: string; plan?: { done?: number; total?: number } | null; next?: number | null; last_error?: string }

/** The supervisor writes its record every minute; three minutes without it is a problem itself. */
const RECORD_STALE_S = 180;

export function OpsJobs() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const jobs = useOpsJobs();
  const [chosen, setChosen] = useState<string>();
  const log = useOpsLog(chosen);

  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: jobs.dataUpdatedAt, every: EVERY.jobs, fetching: jobs.isFetching }} />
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

              <section className={css.section}>
                <h2>{t('ops.downloads')}</h2>
                <div className={css.scroll}>
                  <table className={css.table}>
                    <thead>
                      <tr>
                        <th>{t('ops.command')}</th>
                        <th>{t('ops.state')}</th>
                        <th className={css.num}>{t('ops.progress')}</th>
                        <th>{t('ops.next')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries((data.downloads ?? {}) as Record<string, Download>)
                        .sort(([, a], [, b]) => Number(a.state === 'complete') - Number(b.state === 'complete'))
                        .map(([command, download]) => (
                          <tr key={command}>
                            <td>
                              <span className={css.key}>{command}</span>
                              {download.last_error && <span className={css.sub}>{download.last_error}</span>}
                            </td>
                            <td>{download.state ? t(`ops.states.${download.state}`, { defaultValue: download.state }) : ''}</td>
                            <td className={css.num}>
                              {download.plan?.total ? `${formatNumber(Math.floor((100 * (download.plan.done ?? 0)) / download.plan.total), lang)} %` : ''}
                            </td>
                            <td>{download.next ? formatTime(download.next * 1000, lang) : ''}</td>
                          </tr>
                        ))}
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

    </>
  );
}
