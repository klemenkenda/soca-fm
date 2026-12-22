// For operators, the first page: each machine with its hardware and how it is used, the database,
// and every open problem of both machines.
import { Fragment } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { EVERY, type OpsMachine, type OpsMachines, useOpsMachines } from '../../api/queries';
import { Curve, levelOf, Meter, OpsTabs, type Level } from '../../components/ops/parts';
import css from '../../components/ops/ops.module.css';
import { Answer } from '../../components/states';
import { formatAge, formatBytes, formatMemory, formatNumber, formatTime } from '../../format';
import page from '../page.module.css';

/** The supervisor writes its record every 15 s; three minutes without it is a problem itself. */
export const RECORD_STALE_S = 180;
/** The other machine is asked every 5 minutes, so its record is that much older when all is well. */
const ASKED_EVERY_S = 300;
/** The supervisor itself raises a problem under this much free space on the data disk. */
const DATA_DISK_MIN_GB = 50;
const CLOCK_WARN_S = 30;

interface Job { state?: string; health?: string }
interface Problem { level?: string; title?: string; text?: string; since?: number; key?: string }

export function heartbeat(machine: OpsMachine): Level {
  if (machine.age_s == null) return 'critical';
  const stale = RECORD_STALE_S + (machine.here ? 0 : ASKED_EVERY_S);
  if (machine.error || machine.age_s > stale) return machine.age_s > 3 * RECORD_STALE_S + 600 ? 'critical' : 'warning';
  return 'ok';
}

export function OpsOverview() {
  const { t } = useTranslation();
  const machines = useOpsMachines();
  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: machines.dataUpdatedAt, every: EVERY.machines, fetching: machines.isFetching }} />
      <Answer query={machines}>
        {(data) => (
          <>
            <Problems data={data} />
            <section className={page.section} aria-label={t('ops.machines')}>
              <div className={css.machines}>
                {data.machines.map((machine) => (
                  <MachineCard key={machine.name ?? String(machine.here)} machine={machine} now={data.now} rows={data.machines.some(hasGpu) ? 2 : 1} />
                ))}
                {data.database ? <DatabaseCard data={data} /> : (
                  <div className={css.machine}>
                    <div className={css.machineHead}>
                      <h2>{t('ops.db.title')}</h2>
                      <span className={css.right}><span className={page.chip} data-level="critical">{t('ops.db.down')}</span></span>
                    </div>
                  </div>
                )}
              </div>
            </section>
          </>
        )}
      </Answer>
    </>
  );
}

function Problems({ data }: { data: OpsMachines }) {
  const { t, i18n } = useTranslation();
  const all = data.machines.flatMap((machine) =>
    (machine.alerts as Problem[]).map((problem) => ({ ...problem, machine: machine.name })),
  );
  all.sort((a, b) => Number(b.level === 'critical') - Number(a.level === 'critical') || (a.since ?? 0) - (b.since ?? 0));
  return (
    <section className={page.section} style={{ marginTop: 0, marginBottom: 24 }}>
      <h2>{t('ops.problems')}</h2>
      {all.length === 0 ? (
        <p className={page.hint}>{t('ops.noProblems')}</p>
      ) : (
        <ul className={page.problems}>
          {all.map((problem, i) => (
            <li key={`${problem.machine}-${problem.key ?? problem.title}-${i}`} data-level={problem.level}>
              {problem.title}
              <small>
                <span className={page.chip}>{problem.machine}</span>{' '}
                {problem.text}
                {problem.since != null && ` (${formatTime(problem.since * 1000, i18n.language)})`}
              </small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Whether a graphics card was measured in the last day. */
const hasGpu = (machine: OpsMachine) => machine.history.some((h) => h[5] != null || h[7] != null);

function MachineCard({ machine, now, rows }: { machine: OpsMachine; now: number; rows: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const facts = machine.facts;
  const sample = machine.sample;
  const level = heartbeat(machine);
  const jobs = Object.values((machine.jobs ?? {}) as Record<string, Job>);
  const count = (health: string) => jobs.filter((job) => job.health === health).length;
  const running = jobs.filter((job) => job.state === 'running').length;
  const history = machine.history;
  const gpus = sample?.gpus ?? []; // a record from before they were measured has none
  const dataDisk = sample?.disks.find((disk) => disk.data);
  const pct = (value: number) => `${formatNumber(value, lang, 0)} %`;
  const offset = machine.clock_offset_s;

  return (
    <article className={css.machine} aria-labelledby={`machine-${machine.name}`}>
      <div className={css.machineHead}>
        <h2 id={`machine-${machine.name}`}>{machine.name ?? t('ops.unknownMachine')}</h2>
        {machine.role && <span className={page.chip}>{t(`ops.roles.${machine.role}`, { defaultValue: machine.role })}</span>}
        <span className={css.right}>
          <span className={page.chip} data-level={level}>
            {machine.age_s == null
              ? t('ops.heartbeat.none')
              : level === 'ok'
                ? t('ops.heartbeat.ok')
                : t('ops.heartbeat.old', { age: formatAge(machine.age_s, lang) })}
          </span>
        </span>
      </div>

      {machine.error && (
        <p className={css.error}>
          {t('ops.notAnswering', { age: machine.answered ? formatAge(now - machine.answered, lang) : t('ops.never') })}
          {' '}
          {machine.error}
        </p>
      )}
      {!machine.here && !machine.error && machine.answered != null && (
        <p className={page.hint}>{t('ops.askedOverSsh', { age: formatAge(now - machine.answered, lang) })}</p>
      )}

      {facts && (
        <dl className={css.spec}>
          <dt>{t('ops.spec.processor')}</dt>
          <dd>
            {facts.processor}
            {facts.cores != null && `, ${t('ops.spec.cores', { count: facts.cores })}`}
            {facts.cores_physical != null && facts.cores_physical !== facts.cores && ` (${t('ops.spec.physical', { count: facts.cores_physical })})`}
          </dd>
          {facts.memory_bytes != null && (
            <>
              <dt>{t('ops.spec.memory')}</dt>
              <dd>{formatMemory(facts.memory_bytes, lang)}</dd>
            </>
          )}
          {gpus.length > 0 && (
            <>
              <dt>{t('ops.spec.gpu')}</dt>
              <dd>{gpus.map((g) => (g.memory_total ? `${g.name}, ${formatMemory(g.memory_total, lang)}` : g.name)).join('; ')}</dd>
            </>
          )}
          <dt>{t('ops.spec.system')}</dt>
          <dd>{facts.system}</dd>
          {facts.boot != null && (
            <>
              <dt>{t('ops.spec.boot')}</dt>
              <dd>{t('ops.spec.since', { time: formatTime(facts.boot * 1000, lang), age: formatAge(now - facts.boot, lang) })}</dd>
            </>
          )}
          {machine.started != null && (
            <>
              <dt>{t('ops.spec.supervisor')}</dt>
              <dd>{t('ops.spec.since', { time: formatTime(machine.started * 1000, lang), age: formatAge(now - machine.started, lang) })}</dd>
            </>
          )}
          {offset != null && (
            <>
              <dt>{t('ops.spec.clock')}</dt>
              <dd>
                {Math.abs(offset) < 2 ? t('ops.spec.clockOk') : t('ops.spec.clockOff', { seconds: formatNumber(offset, lang, 0) })}
                {Math.abs(offset) >= CLOCK_WARN_S && <> <span className={page.chip} data-level="warning">{t('ops.levels.warning')}</span></>}
              </dd>
            </>
          )}
        </dl>
      )}

      {sample && (
        <div className={css.meters}>
          {sample.cpu_pct != null && (
            <Meter
              label={t('ops.cpu')}
              value={pct(sample.cpu_pct)}
              detail={sample.load ? t('ops.load', { load: formatNumber(sample.load[0]!, lang, 2) }) : undefined}
              share={sample.cpu_pct / 100}
              level={levelOf(sample.cpu_pct / 100, 0.9, 0.98)}
            />
          )}
          {sample.cpu_temp_c != null && <Temperature label={t('ops.cpuTemp')} value={sample.cpu_temp_c} />}
          {sample.memory_pct != null && facts?.memory_bytes != null && (
            <Meter
              label={t('ops.memory')}
              value={pct(sample.memory_pct)}
              detail={t('ops.ofTotal', { used: formatMemory(sample.memory_used ?? 0, lang), total: formatMemory(facts.memory_bytes, lang) })}
              share={sample.memory_pct / 100}
              level={levelOf(sample.memory_pct / 100, 0.88, 0.96)}
              part={
                sample.memory_vm
                  ? { share: sample.memory_vm / facts.memory_bytes, text: t('ops.memoryVm', { size: formatMemory(sample.memory_vm, lang) }) }
                  : undefined
              }
            />
          )}
          {gpus.map((gpu, i) => {
            const n = gpus.length > 1 ? ` ${i + 1}` : '';
            return (
              <Fragment key={i}>
                {/* a card at full load does its work: only its heat and its memory can be too high */}
                {gpu.gpu_pct != null && <Meter label={t('ops.gpu') + n} value={pct(gpu.gpu_pct)} share={gpu.gpu_pct / 100} level="ok" />}
                {gpu.memory_used != null && !!gpu.memory_total && (
                  <Meter
                    label={t('ops.gpuMemory') + n}
                    value={pct((100 * gpu.memory_used) / gpu.memory_total)}
                    detail={t('ops.ofTotal', { used: formatMemory(gpu.memory_used, lang), total: formatMemory(gpu.memory_total, lang) })}
                    share={gpu.memory_used / gpu.memory_total}
                    level={levelOf(gpu.memory_used / gpu.memory_total, 0.95, 0.99)}
                  />
                )}
                {gpu.temp_c != null && (
                  <Temperature
                    label={t('ops.gpuTemp') + n}
                    value={gpu.temp_c}
                    detail={
                      gpu.power_w == null || gpu.power_limit_w == null
                        ? undefined
                        : t('ops.power', { now: formatNumber(gpu.power_w, lang, 0), limit: formatNumber(gpu.power_limit_w, lang, 0) })
                    }
                  />
                )}
              </Fragment>
            );
          })}
          {sample.disks.map((disk) => {
            const share = disk.total ? disk.used / disk.total : null;
            const level: Level =
              disk.data && disk.free < DATA_DISK_MIN_GB * 1e9 ? 'critical' : levelOf(share, 0.88, 0.96);
            return (
              <Meter
                key={disk.mount}
                label={t('ops.disk', { mount: disk.mount })}
                tag={disk.data ? t('ops.dataDisk') : undefined}
                value={t('ops.free', { free: formatBytes(disk.free, lang) })}
                detail={t('ops.ofSize', { total: formatBytes(disk.total, lang) })}
                share={share}
                level={level}
              />
            );
          })}
        </div>
      )}

      {history.length > 1 && (
        <div className={css.curves} data-rows={rows}>
          <Curve label={t('ops.curves.cpu')} points={history.map((h) => [h[0]!, h[1] ?? null])} format={pct} max={100} />
          <Curve label={t('ops.curves.memory')} points={history.map((h) => [h[0]!, h[2] ?? null])} format={pct} max={100} />
          <Curve
            label={t('ops.curves.dataFree')}
            points={history.map((h) => [h[0]!, h[3] ?? null])}
            format={(v) => `${formatNumber(v, lang, 0)}\u00a0GB`}
            max={dataDisk && dataDisk.total / 1e9}
          />
          {hasGpu(machine) && (
            <>
              <Curve label={t('ops.curves.gpu')} points={history.map((h) => [h[0]!, h[5] ?? null])} format={pct} max={100} />
              <Curve label={t('ops.curves.gpuMemory')} points={history.map((h) => [h[0]!, h[6] ?? null])} format={pct} max={100} />
              <Curve label={t('ops.curves.gpuTemp')} points={history.map((h) => [h[0]!, h[7] ?? null])} format={(v) => `${formatNumber(v, lang, 0)}\u00a0°C`} max={100} />
            </>
          )}
        </div>
      )}

      {jobs.length > 0 && (
        <ul className={css.counts}>
          <li><b>{formatNumber(jobs.length, lang)}</b>{t('ops.count.jobs')}</li>
          <li><b>{formatNumber(running, lang)}</b>{t('ops.count.running')}</li>
          {(['warning', 'critical'] as const).map((health) =>
            count(health) > 0 ? (
              <li key={health}><b>{formatNumber(count(health), lang)}</b><span className={page.chip} data-level={health}>{t(`ops.healths.${health}`)}</span></li>
            ) : null,
          )}
          <li><Link to="/ops/live">{t('ops.tabs.live')}</Link></li>
          <li><Link to="/ops/processes">{t('ops.tabs.processes')}</Link></li>
        </ul>
      )}
    </article>
  );
}

/** Degrees on a bar of 0 to 100 °C; processors and graphics cards slow down by themselves from about 85 to 95. */
function Temperature({ label, value, detail }: { label: string; value: number; detail?: string }) {
  const { i18n } = useTranslation();
  return (
    <Meter
      label={label}
      value={`${formatNumber(value, i18n.language, 0)}\u00a0°C`}
      detail={detail}
      share={value / 100}
      level={levelOf(value / 100, 0.84, 0.92)}
    />
  );
}

const SERVER = 'PostgreSQL';
const EXTENSIONS = { timescaledb: 'TimescaleDB', postgis: 'PostGIS' };

function DatabaseCard({ data }: { data: OpsMachines }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const db = data.database!;
  const lag = db.loader_lag_s;
  const extensions = Object.entries(EXTENSIONS).filter(([id]) => db.extensions[id]);
  const lagLevel: Level = lag == null ? 'warning' : lag > 1800 ? 'critical' : lag > 300 ? 'warning' : 'ok';
  return (
    <article className={`${css.machine} ${css.database}`} aria-labelledby="machine-db">
      <div className={css.machineHead}>
        <h2 id="machine-db">{t('ops.db.title')}</h2>
        <span className={css.right}><span className={page.chip} data-level="ok">{t('ops.db.up')}</span></span>
      </div>
      <dl className={css.spec}>
        <dt>{t('ops.db.software')}</dt>
        <dd title={[`${SERVER} ${db.version}`, ...extensions.map(([id, name]) => `${name} ${db.extensions[id]}`)].join(', ')}>
          {extensions.length > 0
            ? t('ops.db.with', { server: SERVER, list: new Intl.ListFormat(lang).format(extensions.map(([, name]) => name)) })
            : SERVER}
        </dd>
        {db.started && (
          <>
            <dt>{t('ops.spec.boot')}</dt>
            <dd>{t('ops.spec.since', { time: formatTime(db.started, lang), age: formatAge(data.now - new Date(db.started).getTime() / 1000, lang) })}</dd>
          </>
        )}
      </dl>
      <div className={css.meters}>
        <Meter label={t('ops.db.size')} value={formatBytes(db.size_bytes, lang)} share={null} level="ok" />
        <Meter
          label={t('ops.db.connections')}
          value={formatNumber(db.connections, lang)}
          detail={t('ops.ofSize', { total: formatNumber(db.max_connections, lang) })}
          share={db.connections / Math.max(1, db.max_connections)}
          level={levelOf(db.connections / Math.max(1, db.max_connections), 0.8, 0.95)}
        />
        <Meter
          label={t('ops.db.lag')}
          value={lag == null ? t('state.noData') : formatAge(lag, lang)}
          share={null}
          level={lagLevel}
        />
      </div>
    </article>
  );
}
