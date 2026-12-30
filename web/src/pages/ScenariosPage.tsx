// The saved scenarios, and the way to a new one for those who may make it.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { useRoadBreaks, useScenarios, useScenarioTypes } from '../api/scenarios';
import { Answer } from '../components/states';
import { formatTime, plainCode } from '../format';
import { seasonOf } from '../components/scenarios/breaks';
import own from '../components/scenarios/scenarios.module.css';
import css from './page.module.css';

const LEVEL: Record<string, string> = { done: 'ok', failed: 'critical' };

export function ScenariosPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const list = useScenarios();
  const types = useScenarioTypes(lang);
  const [season] = useState(() => seasonOf(new Date()));
  const roads = useRoadBreaks(season, 'hospital'); // the way there is shown to those whom it answers
  return (
    <>
      <h1>{t('scenario.title')}</h1>
      <p className={css.lead}>{t('scenario.lead')}</p>
      {roads.data && (
        <Link className={own.roads} to="/scenarios/roads">
          <b>{t('roadBreaks.title')}</b>
          <span>{t('roadBreaks.short')}</span>
        </Link>
      )}
      <Answer query={list}>
        {(data) => (
          <>
            {data.may_create && (
              <p>
                <Link className={own.new} to="/scenarios/new">{t('scenario.new')}</Link>
              </p>
            )}
            {data.items.length === 0 ? (
              <p className={css.hint}>{t(data.may_create ? 'scenario.noneYet' : 'scenario.none')}</p>
            ) : (
              <div className={css.scroll}>
                <table className={css.table}>
                  <thead>
                    <tr>
                      <th>{t('scenario.scenario')}</th>
                      <th>{t('scenario.lastRun')}</th>
                      <th>{t('scenario.savedBy')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((s) => (
                      <tr key={s.scenario_id}>
                        <td>
                          <Link to={`/scenarios/${s.scenario_id}`}>{s.title}</Link>
                          <span className={css.sub}>{types.data?.kinds.get(s.type)?.name ?? plainCode(s.type)}</span>
                        </td>
                        <td>
                          <span className={css.chip} data-level={LEVEL[s.last_run_status ?? '']}>
                            {s.last_run_status ? t(`scenario.status.${s.last_run_status}`) : t('scenario.notRun')}
                          </span>
                          {s.last_run_finished_at && (
                            <span className={css.sub}>{formatTime(s.last_run_finished_at, lang)}</span>
                          )}
                        </td>
                        <td>
                          {s.owner}
                          <span className={css.sub}>{formatTime(s.created_at, lang)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </Answer>
    </>
  );
}
