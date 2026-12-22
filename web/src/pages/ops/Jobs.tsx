// For operators: the jobs the scheduler runs on this machine, and a job's log.
import { Fragment, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { EVERY, useOpsJobs, useOpsLog } from '../../api/queries';
import ops from '../../components/ops/ops.module.css';
import { LogTail, OpsTabs } from '../../components/ops/parts';
import { Answer, Stale } from '../../components/states';
import { Value } from '../../components/Value';
import { formatAge, formatTime } from '../../format';
import css from '../page.module.css';

interface Service { title?: string; group?: string; kind?: string; every?: number; critical?: boolean }
interface Job { state?: string; health?: string; last_ok?: number | null; last_write?: number | null; fails?: number }
interface Problem { level?: string; title?: string; text?: string; since?: number; job?: string }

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
                <div className={ops.host}>
                  <span className={ops.hostName}>
                    {data.host}
                    {data.role && <span className={css.chip}>{t(`ops.roles.${data.role}`, { defaultValue: data.role })}</span>}
                  </span>
                  <Value label={t('ops.host')} value={data.free_gb} unit="GB" time={data.now * 1000 - (data.age_s ?? 0) * 1000} maxDigits={0} />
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
                  <table className={`${css.table} ${ops.table}`}>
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
                          <Fragment key={name}>
                          <tr>
                            <td>
                              <span className={css.key}>{name}</span>
                              <span className={css.sub}>{services[name]!.title}</span>
                            </td>
                            <td className={ops.short}>{job.state ? t(`ops.states.${job.state}`, { defaultValue: job.state }) : ''}</td>
                            <td>
                              {job.health && (
                                <span className={css.chip} data-level={job.health}>
                                  {t(`ops.healths.${job.health}`, { defaultValue: job.health })}
                                </span>
                              )}
                            </td>
                            {/* a job that runs all the time never ends well: when it last wrote */}
                            <td className={ops.short}>
                              {job.last_ok
                                ? formatAge(data.now - job.last_ok, lang)
                                : job.last_write
                                  ? t('ops.wrote', { age: formatAge(data.now - job.last_write, lang) })
                                  : ''}
                            </td>
                            <td className={css.num}>
                              <button type="button" className={css.button} aria-expanded={chosen === name} onClick={() => setChosen(chosen === name ? undefined : name)}>
                                {t('ops.log')}
                              </button>
                            </td>
                          </tr>
                          {/* the log opens under its job */}
                          {chosen === name && (
                            <tr className={ops.logRow}>
                              <td colSpan={5}>
                                <div className={ops.logBox}>
                                <p className={css.hint}>{t('ops.logOf', { job: name })}</p>
                                <Answer query={log} isEmpty={(d) => d.lines.length === 0}>
                                  {(d) => <LogTail text={d.lines.join('\n')} />}
                                </Answer>
                                </div>
                              </td>
                            </tr>
                          )}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>

              <p className={css.section}>
                {t('ops.history.moved')}
                <Link to="/ops/history">{t('ops.tabs.history')}</Link>
              </p>
            </>
          );
        }}
      </Answer>

    </>
  );
}
