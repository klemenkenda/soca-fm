// For operators: every live service on every machine at a glance: is it healthy, how old is its
// newest data against how often it should come, how did its last runs end, which feeds are late.
import { useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import { EVERY, type OpsMachine, useOpsLog, useOpsMachines } from '../../api/queries';
import { OpsTabs, RunStrip, type Level, type Run } from '../../components/ops/parts';
import css from '../../components/ops/ops.module.css';
import { Answer } from '../../components/states';
import { formatAge, formatPeriod } from '../../format';
import page from '../page.module.css';

interface Service { title?: string; group?: string; kind?: string; every?: number; critical?: boolean; limits?: Record<string, number> }
interface Job {
  state?: string; health?: string; standby?: boolean; last_write?: number | null; last_ok?: number | null;
  feeds?: Record<string, number>; rows?: number; errors?: number; next?: number | null;
  /** atena standing in for sentinel with only some feeds: the ones it collects now */
  covers?: string[];
}

const ORDER: Record<string, number> = { critical: 0, warning: 1, ok: 2 };

function worst(levels: (string | undefined)[]): Level {
  if (levels.includes('critical')) return 'critical';
  return levels.includes('warning') ? 'warning' : 'ok';
}

/** How far into its expected period the newest data is: 1 at one period, the bar is full at two. */
function freshness(job: Job, service: Service, now: number): { age: number | null; share: number; level: Level } {
  // standing in with some feeds: as fresh as the oldest of them against its own limit
  if (job.covers?.length) {
    const limits = service.limits ?? {};
    const ratios = job.covers.map((f) => ({ age: job.feeds?.[f] != null ? Math.max(0, now - job.feeds[f]!) : null, limit: (limits[f] ?? service.every ?? 60) * 60 }));
    if (ratios.some((r) => r.age == null)) return { age: null, share: 0, level: 'ok' };
    const worstRatio = ratios.reduce((w, r) => (r.age! / r.limit > w.age! / w.limit ? r : w));
    const ratio = worstRatio.age! / worstRatio.limit;
    return { age: worstRatio.age, share: Math.min(1, ratio / 2), level: ratio > 2 ? 'critical' : ratio > 1 ? 'warning' : 'ok' };
  }
  const last = job.last_write ?? job.last_ok ?? null;
  if (last == null) return { age: null, share: 0, level: 'ok' };
  const age = Math.max(0, now - last);
  const period = Math.max(60, (service.every ?? 60) * 60);
  const ratio = age / period;
  return { age, share: Math.min(1, ratio / 2), level: ratio > 3 ? 'critical' : ratio > 1.5 ? 'warning' : 'ok' };
}

export function OpsLive() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const machines = useOpsMachines();
  const [chosen, setChosen] = useState<string>();
  const log = useOpsLog(chosen);

  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: machines.dataUpdatedAt, every: EVERY.machines, fetching: machines.isFetching }} />
      <Answer query={machines}>
        {(data) => {
          const live = new Map<string, Service>();
          for (const machine of data.machines) {
            for (const [name, service] of Object.entries((machine.services ?? {}) as Record<string, Service>)) {
              if (service.group === 'live' && !live.has(name)) live.set(name, service);
            }
          }
          const jobOf = (machine: OpsMachine, name: string) => ((machine.jobs ?? {}) as Record<string, Job>)[name];
          const rows = [...live.entries()].map(([name, service]) => ({
            name,
            service,
            level: worst(data.machines.map((m) => (jobOf(m, name)?.standby ? 'ok' : jobOf(m, name)?.health))),
          }));
          rows.sort((a, b) => ORDER[a.level]! - ORDER[b.level]! || Number(!!b.service.critical) - Number(!!a.service.critical) || a.name.localeCompare(b.name));
          const healthy = rows.filter((row) => row.level === 'ok').length;
          const here = data.machines.find((m) => m.here);

          return (
            <>
              <p className={page.lead}>{t('ops.live.summary', { healthy, count: rows.length })}</p>
              <div className={css.board} style={{ '--machines': data.machines.length } as CSSProperties}>
                <div className={css.boardHead} aria-hidden="true">
                  <span>{t('ops.live.service')}</span>
                  {data.machines.map((m) => <span key={m.name ?? String(m.here)}>{m.name}</span>)}
                </div>
                {rows.map(({ name, service, level }) => (
                  <button
                    key={name}
                    type="button"
                    className={css.boardRow}
                    data-level={level}
                    aria-pressed={chosen === name}
                    onClick={() => setChosen(chosen === name ? undefined : name)}
                  >
                    <span className={css.service}>
                      <strong>{service.title || name}</strong>
                      <span>
                        {name}
                        {service.critical && `, ${t('ops.live.critical')}`}
                      </span>
                    </span>
                    {data.machines.map((machine) => {
                      const job = jobOf(machine, name);
                      const own = ((machine.services ?? {}) as Record<string, Service>)[name] ?? service;
                      if (!job) return <span key={machine.name ?? String(machine.here)} className={css.notHere}>{t('ops.live.notHere')}</span>;
                      return <Cell key={machine.name ?? String(machine.here)} job={job} service={own} runs={(machine.runs[name] ?? []) as Run[]} now={data.now} lang={lang} />;
                    })}
                  </button>
                ))}
              </div>
              {chosen && here && (
                <section className={page.section}>
                  <h2>{t('ops.logOf', { job: chosen })}</h2>
                  <p className={page.hint}>{t('ops.live.logHere', { machine: here.name })}</p>
                  <Answer query={log} isEmpty={(d) => d.lines.length === 0}>
                    {(d) => <pre className={page.log}>{d.lines.join('\n')}</pre>}
                  </Answer>
                </section>
              )}
            </>
          );
        }}
      </Answer>
    </>
  );
}

function Cell({ job, service, runs, now, lang }: { job: Job; service: Service; runs: Run[]; now: number; lang: string }) {
  const { t } = useTranslation();
  if (job.standby || job.state === 'standby') {
    return (
      <span className={css.cell}>
        <span className={css.cellTop}>
          <span className={page.chip}>{t('ops.states.standby')}</span>
          <span>{t('ops.live.standby')}</span>
        </span>
      </span>
    );
  }
  const fresh = freshness(job, service, now);
  const limits = service.limits ?? {};
  // only the feeds the service promises (its limits), and of them only the late ones by name; standing in
  // for sentinel with some feeds, only those: sentinel has the others
  const promised = Object.entries(job.feeds ?? {}).filter(([feed]) => limits[feed] != null && (!job.covers?.length || job.covers.includes(feed)));
  const late = promised.filter(([feed, last]) => now - last > limits[feed]! * 60);
  return (
    <span className={css.cell}>
      <span className={css.cellTop}>
        {job.health && (
          <span className={page.chip} data-level={job.health}>
            {t(`ops.states.${job.state}`, { defaultValue: job.state ?? '' })}
          </span>
        )}
        <span>
          {fresh.age == null ? t('ops.live.noData') : t('ops.live.dataAge', { age: formatAge(fresh.age, lang) })}
          {service.every != null && `, ${t('ops.live.every', { period: formatPeriod(Math.round(service.every * 60)) })}`}
        </span>
      </span>
      <span
        className={css.fresh}
        data-level={fresh.level}
        role="meter"
        aria-label={t('ops.live.freshness')}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(fresh.share * 100)}
      >
        <span style={{ display: 'block', height: '100%', width: `${fresh.share * 100}%` }} />
      </span>
      <RunStrip runs={runs} />
      {job.covers?.length ? <span className={css.feeds}>{t('ops.live.covers', { feeds: job.covers.join(', ') })}</span> : null}
      {promised.length > 1 && (
        <span className={css.feeds}>
          {late.length === 0 ? (
            <span>{t('ops.live.feedsOk', { count: promised.length })}</span>
          ) : (
            late.map(([feed, last]) => (
              <span key={feed} data-level="warning">
                {t('ops.live.feed', { feed, age: formatAge(now - last, lang) })}
              </span>
            ))
          )}
        </span>
      )}
    </span>
  );
}
