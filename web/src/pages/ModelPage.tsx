// A forecasting model: what it is, what it is given and how often, how good it was on history beside
// the other models of the same series, and its newest runs.
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router';

import { useForecastModel, useQuantities, type ForecastModel } from '../api/queries';
import { Answer } from '../components/states';
import css from '../components/status/status.module.css';
import { StateIcon } from '../components/status/StateIcon';
import { formatDay, formatDuration, formatNumber, formatTime, formatUnit, plainCode } from '../format';
import { r2Text } from '../components/r2';
import page from './page.module.css';

type Group = ForecastModel['groups'][number];

export function ModelPage() {
  const { name = '' } = useParams();
  const { t } = useTranslation();
  const model = useForecastModel(name);
  return (
    <>
      <p className={page.crumbs}>
        <Link to="/forecasts">{t('forecasts.title')}</Link>
      </p>
      <Answer query={model}>
        {(data) => (
          <>
            <h1>{t(`forecast.model.${data.name}`, { defaultValue: data.name })}</h1>
            <p className={page.lead}>{t(`model.about.${data.name}`, { defaultValue: t('model.noAbout') })}</p>
            <dl className={page.facts}>
              <dt>{t('model.kind')}</dt>
              <dd>{t(`model.kinds.${data.kind}`, { defaultValue: data.kind })}</dd>
              <dt>{t('model.training')}</dt>
              <dd>{t(`model.trained.${data.name}`, { defaultValue: '–' })}</dd>
              <dt>{t('model.reads')}</dt>
              <dd>{t(`model.input.${data.name}`, { defaultValue: '–' })}</dd>
              <dt>{t('model.origin')}</dt>
              <dd>
                {t(`model.from.${data.name}`, { defaultValue: '–' })}{' '}
                {(data.name.startsWith('chronos2') || data.name === 'river_mix') && (
                  <a href="https://huggingface.co/amazon/chronos-2">{t('model.card')}</a>
                )}
              </dd>
              <dt>{t('model.version')}</dt>
              <dd>{`${data.name}, ${data.version}`}</dd>
            </dl>
            {data.groups.map((g) => (
              <OfGroup key={g.id} group={g} model={data} />
            ))}
            <section className={page.section}>
              <h2>{t('model.reading')}</h2>
              <dl className={page.facts}>
                {(['r2', 'rmse', 'share', 'skill', 'coverage'] as const).map((k) => (
                  <Meaning key={k} term={t(`model.terms.${k}`)} text={t(`model.means.${k}`)} />
                ))}
              </dl>
            </section>
          </>
        )}
      </Answer>
    </>
  );
}

function Meaning({ term, text }: { term: string; text: string }) {
  return (
    <>
      <dt>{term}</dt>
      <dd>{text}</dd>
    </>
  );
}

function OfGroup({ group, model }: { group: Group; model: ForecastModel }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  const leads = [...new Set(group.quantities.map((q) => q.lead_bucket))].sort((a, b) => a - b);
  const compared = [...new Set(group.models.map((m) => m.lead_bucket))].sort((a, b) => a - b);
  const names = [...new Set(group.models.map((m) => m.model))];
  const codes = [...new Set(group.quantities.map((q) => q.quantity ?? ''))];
  const own = group.models.filter((m) => m.model === model.name);
  const percent = (v: number, signed = false) =>
    `${signed && v > 0 ? '+' : ''}${formatNumber(100 * v, lang, Math.abs(v) < 0.1 ? 1 : 0)} %`;
  const r2 = (v: number | null | undefined) => (v == null ? '–' : `R² ${r2Text(v, lang, t)}`);
  const period = (rows: { first: string; last: string; n: number }[]) => ({
    from: formatDay(rows.map((m) => m.first).sort()[0]!, lang),
    to: formatDay(
      rows
        .map((m) => m.last)
        .sort()
        .at(-1)!,
      lang,
    ),
    n: formatNumber(
      rows.reduce((sum, m) => sum + m.n, 0),
      lang,
    ),
  });
  const head = (first: string, leads: number[]) => (
    <thead>
      <tr>
        <th>{first}</th>
        {leads.map((b) => (
          <th key={b}>{t(`forecast.leads.${b}`)}</th>
        ))}
      </tr>
    </thead>
  );
  const title = t(`forecasts.group.${group.id}`, { defaultValue: group.title });
  return (
    <section className={page.section} aria-label={title}>
      <h2>{title}</h2>
      <div className={css.facts}>
        <p>
          {[
            t(group.shown ? 'model.shown' : 'model.notShown'),
            t('forecasts.run', {
              count: group.n_series,
              n: formatNumber(group.n_series, lang),
              horizon: formatDuration(group.horizon_s, lang),
              every: formatDuration(group.every_s, lang),
            }),
            t('model.context', { context: formatDuration(group.context_s, lang) }),
            group.weather.length > 0 &&
              t('model.weather', {
                fields: group.weather.map((f) => t(`model.field.${f}`, { defaultValue: f })).join(', '),
              }),
            group.band_widened && t('model.widened'),
          ]
            .filter(Boolean)
            .join(' ')}{' '}
          <Link to={`/forecasts?group=${encodeURIComponent(group.id)}`}>{t('model.places')}</Link>
        </p>
      </div>
      {group.quantities.length === 0 ? (
        <p className={page.hint}>{t('model.notTried')}</p>
      ) : (
        <>
          <div className={page.group}>
            <h3>{t('model.byQuantity')}</h3>
            <div className={page.scroll}>
              <table className={`${page.table} ${css.leads}`}>
                {head(t('forecasts.quantity'), leads)}
                <tbody>
                  {codes.map((code) => {
                    const mine = group.quantities.filter((q) => (q.quantity ?? '') === code);
                    return (
                      <tr key={code}>
                        <td>
                          {quantities.data?.get(code)?.name ?? plainCode(code)}
                          <span className={page.sub}>
                            {t('forecasts.seriesCount', { count: Math.max(...mine.map((q) => q.n_series)) })}
                          </span>
                        </td>
                        {leads.map((b) => {
                          const q = mine.find((x) => x.lead_bucket === b);
                          return (
                            <td key={b}>
                              <span className={css.r2}>{r2(q?.r2)}</span>
                              {q?.rmse != null && (
                                <span className={page.sub}>
                                  {t('forecasts.rmse', {
                                    value: `${formatNumber(Number(q.rmse.toPrecision(2)), lang, 3)} ${formatUnit(q.unit)}`,
                                  })}
                                </span>
                              )}
                              {q?.share != null && (
                                <span className={page.sub}>{t('forecasts.share', { share: percent(q.share) })}</span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className={css.reading}>{t('model.period', period(group.quantities))}</p>
          </div>
          {own.length > 0 && (
            <div className={page.group}>
              <h3>{t('model.beside')}</h3>
              <div className={page.scroll}>
                <table className={`${page.table} ${css.leads}`}>
                  {head(t('model.model'), compared)}
                  <tbody>
                    {names.map((n) => {
                      const name = t(`forecast.model.${n}`, { defaultValue: n });
                      return (
                        <tr key={n} className={n === model.name ? css.own : undefined}>
                          <td>
                            {n === model.name ? (
                              <b>{name}</b>
                            ) : (
                              <Link to={`/forecasts/models/${encodeURIComponent(n)}`}>{name}</Link>
                            )}
                          </td>
                          {compared.map((b) => {
                            const m = group.models.find((x) => x.model === n && x.lead_bucket === b);
                            return (
                              <td key={b}>
                                <span className={css.r2}>{r2(m?.r2)}</span>
                                {m?.skill != null && n !== model.reference && (
                                  <span className={page.sub}>
                                    {t('model.skillIs', { skill: percent(m.skill, true) })}
                                  </span>
                                )}
                                {m?.coverage_80 != null && (
                                  <span className={page.sub}>
                                    {t('model.coverageIs', { share: percent(m.coverage_80) })}
                                  </span>
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className={css.reading}>{t('model.same', period(own))}</p>
            </div>
          )}
        </>
      )}
      {group.runs.length > 0 && (
        <details className={css.runs}>
          <summary>{t('model.runs')}</summary>
          <div className={page.scroll}>
            <table className={page.table}>
              <thead>
                <tr>
                  <th>{t('model.issued')}</th>
                  <th>{t('model.made')}</th>
                  <th className={page.num}>{t('model.seconds')}</th>
                  <th className={page.num}>{t('model.values')}</th>
                  <th>{t('model.device')}</th>
                </tr>
              </thead>
              <tbody>
                {group.runs.map((r, i) => (
                  <tr key={r.issue_time}>
                    <td>
                      <span className={page.placeCell}>
                        {formatTime(r.issue_time, lang)}
                        {i === 0 && <StateIcon state={group.state} size={16} />}
                      </span>
                    </td>
                    <td>{formatTime(r.made_at, lang)}</td>
                    <td className={page.num}>{r.seconds == null ? '–' : `${formatNumber(r.seconds, lang, 2)} s`}</td>
                    <td className={page.num}>{r.values == null ? '–' : formatNumber(r.values, lang)}</td>
                    <td>{r.device == null ? '–' : t(`model.devices.${r.device}`, { defaultValue: r.device })}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}
