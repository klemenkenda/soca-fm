// For operators: what runs on each machine: the processes of the scheduler's jobs, Python processes
// of this project started by hand, and what holds the most memory.
import { useTranslation } from 'react-i18next';

import { EVERY, useOpsMachines } from '../../api/queries';
import css from '../../components/ops/ops.module.css';
import { OpsTabs } from '../../components/ops/parts';
import { Answer } from '../../components/states';
import { formatAge, formatMemory, formatNumber } from '../../format';
import page from '../page.module.css';

export function OpsProcesses() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const machines = useOpsMachines();
  const pct = (value: number | null | undefined) => (value == null ? '' : `${formatNumber(value, lang, 0)} %`);

  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: machines.dataUpdatedAt, every: EVERY.machines, fetching: machines.isFetching }} />
      <p className={page.lead}>{t('ops.proc.lead')}</p>
      <Answer query={machines}>
        {(data) => (
          <>
            {data.machines.map((machine) => {
              const sample = machine.sample;
              const services = (machine.services ?? {}) as Record<string, { title?: string }>;
              const jobs = (machine.jobs ?? {}) as Record<string, { state?: string; restarts?: unknown[] }>;
              return (
                <section key={machine.name ?? String(machine.here)} className={page.section}>
                  <h2>{machine.name}</h2>
                  {!sample ? (
                    <p className={page.hint}>{t('ops.proc.noRecord')}</p>
                  ) : (
                    <>
                      <div className={page.scroll}>
                        <table className={`${page.table} ${css.table}`} aria-label={t('ops.proc.jobs', { machine: machine.name })}>
                          <thead>
                            <tr>
                              <th>{t('ops.job')}</th>
                              <th className={page.num}>{t('ops.proc.pid')}</th>
                              <th>{t('ops.proc.started')}</th>
                              <th className={page.num}>{t('ops.memory')}</th>
                              <th className={page.num}>{t('ops.proc.cpu')}</th>
                              <th className={page.num}>{t('ops.proc.children')}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {sample.processes.map((p) => (
                              <tr key={`${p.job}-${p.pid}`}>
                                <td>
                                  <span className={page.key}>{p.job}</span>
                                  {services[p.job]?.title && <span className={page.sub}>{services[p.job]!.title}</span>}
                                  {/* it has a process, so it runs: said only when the scheduler thinks otherwise */}
                                  {jobs[p.job]?.state && jobs[p.job]!.state !== 'running' && (
                                    <span className={page.sub}>{t(`ops.states.${jobs[p.job]!.state}`, { defaultValue: jobs[p.job]!.state })}</span>
                                  )}
                                </td>
                                <td className={page.num}>{p.pid}</td>
                                <td className={css.short}>{formatAge(sample.at - p.started, lang)}</td>
                                <td className={page.num}>{formatMemory(p.rss, lang)}</td>
                                <td className={page.num}>{pct(p.cpu_pct)}</td>
                                <td className={page.num}>{formatNumber(p.children, lang)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>

                      <div className={page.group}>
                        <h3>{t('ops.proc.others')}</h3>
                        {sample.others.length === 0 ? (
                          <p className={page.hint}>{t('ops.proc.noOthers')}</p>
                        ) : (
                          <div className={page.scroll}>
                            <table className={`${page.table} ${css.table}`}>
                              <thead>
                                <tr>
                                  <th>{t('ops.proc.command')}</th>
                                  <th className={page.num}>{t('ops.proc.pid')}</th>
                                  <th>{t('ops.proc.started')}</th>
                                  <th className={page.num}>{t('ops.memory')}</th>
                                  <th className={page.num}>{t('ops.proc.cpu')}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {sample.others.map((p) => (
                                  <tr key={p.pid}>
                                    <td><span className={page.key}>{p.command}</span></td>
                                    <td className={page.num}>{p.pid}</td>
                                    <td className={css.short}>{p.started == null ? '' : formatAge(sample.at - p.started, lang)}</td>
                                    <td className={page.num}>{p.rss == null ? '' : formatMemory(p.rss, lang)}</td>
                                    <td className={page.num}>{pct(p.cpu_pct)}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>

                      <div className={page.group}>
                        <h3>{t('ops.proc.top')}</h3>
                        <div className={`${page.scroll} ${css.small}`}>
                          <table className={`${page.table} ${css.table}`}>
                            <thead>
                              <tr>
                                <th>{t('ops.proc.name')}</th>
                                <th className={page.num}>{t('ops.proc.pid')}</th>
                                <th className={page.num}>{t('ops.memory')}</th>
                              </tr>
                            </thead>
                            <tbody>
                              {sample.top.map((p) => (
                                <tr key={p.pid}>
                                  <td>{p.name}</td>
                                  <td className={page.num}>{p.pid}</td>
                                  <td className={page.num}>{formatMemory(p.rss, lang)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </>
                  )}
                </section>
              );
            })}
          </>
        )}
      </Answer>
    </>
  );
}
