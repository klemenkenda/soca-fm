// One scenario: its assumptions, its runs, and the result of the run that is chosen (the newest finished one).
import { useTranslation } from 'react-i18next';
import { useParams, useSearchParams } from 'react-router';

import { Link, useGo } from '../components/Link';
import { TabName } from '../components/TabName';
import { ApiError } from '../api/client';
import {
  isExposure,
  underWay,
  useRunScenario,
  useScenario,
  useScenarios,
  type Scenario,
} from '../api/scenarios';
import account from '../components/account/account.module.css';
import { Assumptions } from '../components/scenarios/Assumptions';
import { ScenarioResult } from '../components/scenarios/ScenarioResult';
import own from '../components/scenarios/scenarios.module.css';
import { Answer, Failed } from '../components/states';
import { formatAge, formatTime } from '../format';
import { useNow } from '../hooks';
import css from './page.module.css';

/** Another scenario of this type to hold against the run. */
function CompareWith({ run, scenario }: { run: number; scenario: Scenario }) {
  const { t } = useTranslation();
  const go = useGo();
  const list = useScenarios();
  const others = (list.data?.items ?? []).filter(
    (s) => s.type === scenario.type && s.scenario_id !== scenario.scenario_id && s.last_run_status === 'done',
  );
  if (others.length === 0) return null;
  return (
    <label className={account.field}>
      {t('scenario.compareWith')}
      <select value="" onChange={(e) => void go(`/scenarios/compare?a=${run}&b=${e.target.value}`)}>
        <option value="" disabled>
          {t('scenario.choose')}
        </option>
        {others.map((s) => (
          <option key={s.scenario_id} value={s.last_run_id ?? ''}>
            {s.title}
          </option>
        ))}
      </select>
    </label>
  );
}

function Found({ scenario }: { scenario: Scenario }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  const run = useRunScenario();
  const [params, setParams] = useSearchParams();
  const pending = scenario.runs.find((r) => underWay(r.status));
  const asked = scenario.runs.find((r) => r.scenario_run_id === Number(params.get('run')) && r.status === 'done');
  const shown = asked ?? scenario.runs.find((r) => r.status === 'done');
  const newest = scenario.runs[0];
  const spec = scenario.spec;
  const wait = !isExposure(spec)
    ? 'scenario.waitRoads'
    : spec.footprint.kind === 'zone' && !spec.area?.length
      ? 'scenario.waitLong'
      : 'scenario.waitShort';

  return (
    <>
      <p className={css.crumbs}>
        <Link to="/scenarios">{t('scenario.title')}</Link>
      </p>
      <TabName name={scenario.title} />
      <h1 className={scenario.description ? undefined : own.title}>{scenario.title}</h1>
      {scenario.description && <p className={css.lead}>{scenario.description}</p>}
      <div className={css.card}>
        <Assumptions spec={scenario.spec} />
        {scenario.may_run && (
          <div className={account.actions}>
            <button
              type="button"
              className={account.primary}
              disabled={run.isPending || pending !== undefined}
              onClick={() => run.mutate(scenario.scenario_id)}
            >
              {t(scenario.runs.length ? 'scenario.runAgain' : 'scenario.run')}
            </button>
            {isExposure(spec) && (
              <Link to={`/scenarios/new?from=${scenario.scenario_id}`}>{t('scenario.copy')}</Link>
            )}
          </div>
        )}
        {run.isError && (
          <Failed
            message={
              run.error instanceof ApiError && run.error.status === 409 ? t('scenario.busy') : t('scenario.notStarted')
            }
          />
        )}
      </div>

      {pending && (
        <div className={own.wait} role="status" style={{ marginTop: 16 }}>
          <span className={own.spin} aria-hidden="true" />
          <p>
            {t(`scenario.status.${pending.status}`)}
            {pending.started_at && (
              <>
                {', '}
                {formatAge(Math.max(0, (now - Date.parse(pending.started_at)) / 1000), lang)}
              </>
            )}
            <small>{t(wait)}</small>
          </p>
        </div>
      )}
      {!pending && newest?.status === 'failed' && (
        <Failed message={t('scenario.failed', { reason: newest.error ?? '' })} />
      )}
      {!pending && scenario.runs.length === 0 && (
        <p className={css.hint} style={{ marginTop: 16 }}>
          {t('scenario.notRunYet')}
        </p>
      )}

      {shown && <ScenarioResult key={shown.scenario_run_id} run={shown.scenario_run_id} />}

      {shown && (
        <section className={css.section}>
          <h2>{t('scenario.compare')}</h2>
          <CompareWith run={shown.scenario_run_id} scenario={scenario} />
          {scenario.runs.length > 1 && (
            <div className={css.scroll} style={{ marginTop: 16 }}>
              <table className={css.table}>
                <thead>
                  <tr>
                    <th>{t('scenario.runs')}</th>
                    <th>{t('scenario.state')}</th>
                    <th>{t('scenario.compare')}</th>
                  </tr>
                </thead>
                <tbody>
                  {scenario.runs.map((r) => {
                    const here = r.scenario_run_id === shown.scenario_run_id;
                    return (
                      <tr key={r.scenario_run_id} className={here ? css.picked : undefined}>
                        <td>
                          {r.status === 'done' ? (
                            <button
                              type="button"
                              className={css.pick}
                              aria-pressed={here}
                              onClick={() => setParams({ run: String(r.scenario_run_id) })}
                            >
                              {formatTime(r.finished_at ?? r.base_time, lang)}
                            </button>
                          ) : (
                            formatTime(r.finished_at ?? r.started_at ?? r.base_time, lang)
                          )}
                        </td>
                        <td>{t(`scenario.status.${r.status}`)}</td>
                        <td>
                          {r.status === 'done' && !here && (
                            <Link to={`/scenarios/compare?a=${r.scenario_run_id}&b=${shown.scenario_run_id}`}>
                              {t('scenario.withShown')}
                            </Link>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </>
  );
}

export function ScenarioPage() {
  const scenario = useScenario(Number(useParams().id));
  return <Answer query={scenario}>{(data) => <Found scenario={data} />}</Answer>;
}
