// Two finished runs beside each other: assumptions, totals, differences, and the limits of both.
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link } from '../components/Link';
import { useScenarioComparison, useScenarioTypes, type ScenarioRun } from '../api/scenarios';
import { Assumptions } from '../components/scenarios/Assumptions';
import { Limits } from '../components/scenarios/ScenarioResult';
import own from '../components/scenarios/scenarios.module.css';
import { Total } from '../components/scenarios/Total';
import { rounded, unitOf } from '../components/scenarios/told';
import { Answer } from '../components/states';
import { formatNumber, formatTime, plainCode } from '../format';
import css from './page.module.css';

function Side({ run }: { run: ScenarioRun }) {
  const { t, i18n } = useTranslation();
  if (!run.summary) return null;
  return (
    <section className={css.card}>
      <h2>
        <Link to={`/scenarios/${run.scenario_id}?run=${run.scenario_run_id}`}>{run.title}</Link>
      </h2>
      <p className={css.hint} style={{ marginBottom: 14 }}>
        {t('scenario.computed', {
          time: formatTime(run.finished_at ?? run.base_time, i18n.language),
          base: formatTime(run.summary.base_time, i18n.language),
        })}
      </p>
      <Assumptions spec={run.summary.assumptions} />
      <Limits summary={run.summary} />
    </section>
  );
}

export function ScenarioComparePage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [params] = useSearchParams();
  const a = Number(params.get('a'));
  const b = Number(params.get('b'));
  const both = useScenarioComparison(a, b);
  const types = useScenarioTypes(lang);
  // the difference of what is shown, so that the three numbers of a row agree
  const change = (x: number, y: number, unit: string) => {
    const d = rounded(y, unit) - rounded(x, unit);
    const text = formatNumber(Math.abs(d), lang, unitOf(unit) ? 1 : 0);
    return `${d > 0 ? '+' : d < 0 ? '−' : ''}${text}`;
  };
  return (
    <>
      <p className={css.crumbs}>
        <Link to="/scenarios">{t('scenario.title')}</Link>
      </p>
      <h1 className={own.title}>{t('scenario.compareTitle')}</h1>
      {!(a > 0 && b > 0) ? (
        <p className={css.lead}>{t('scenario.compareHow')}</p>
      ) : (
        <Answer
          query={both}
          failed={(status) =>
            status === 409 ? t('scenario.compareNotDone') : status === 422 ? t('scenario.compareTypes') : undefined
          }
        >
          {(data) => (
            <>
              <div className={css.scroll}>
                <table className={css.table}>
                  <thead>
                    <tr>
                      <th>{t('scenario.inside')}</th>
                      <th className={css.num}>{data.a.title}</th>
                      <th className={css.num}>{data.b.title}</th>
                      <th className={css.num}>{t('scenario.difference')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((x) => (
                      <tr key={x.indicator}>
                        <td>{types.data?.indicators.get(x.indicator)?.name ?? plainCode(x.indicator)}</td>
                        <td className={css.num}>
                          <Total total={x.a} />
                        </td>
                        <td className={css.num}>
                          <Total total={x.b} />
                        </td>
                        <td className={css.num}>
                          {x.a.value == null || x.b.value == null
                            ? t('scenario.notTold')
                            : `${change(x.a.value, x.b.value, x.unit)} ${unitOf(x.unit)}`}
                          {!!x.a.value && x.b.value != null && x.b.value !== x.a.value && (
                            <span className={own.percent}>
                              {x.b.value > x.a.value ? '+' : '−'}
                              {formatNumber(Math.abs((100 * (x.b.value - x.a.value)) / x.a.value), lang, 0)} %
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className={own.sides}>
                <Side run={data.a} />
                <Side run={data.b} />
              </div>
            </>
          )}
        </Answer>
      )}
    </>
  );
}
