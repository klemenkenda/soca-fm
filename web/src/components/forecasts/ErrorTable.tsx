// The RMSE of a group's forecasts by prediction horizon, in the unit of what is measured.
import { useTranslation } from 'react-i18next';

import { useQuantities, type ForecastGroup } from '../../api/queries';
import { formatNumber, formatUnit, plainCode } from '../../format';
import css from './errors.module.css';
import { DEPTH } from './Wells';

/** Two digits: an error is not known to more. */
export const rough = (v: number, lang: string) => formatNumber(Number(v.toPrecision(2)), lang, 3);

export function ErrorTable({ errors: given }: { errors: ForecastGroup['errors'] | undefined }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  // after an update the browser may still hold an answer of the version before, without these numbers
  const errors = (given ?? []).filter((e) => Number.isFinite(e.rmse));
  if (errors.length === 0) return null;
  const nameOf = (code: string | null | undefined) =>
    // of the wells there is one quantity, with a long name: the page already says that it is groundwater
    code === DEPTH ? t('forecasts.group.groundwater') : code ? (quantities.data?.get(code)?.name ?? plainCode(code)) : '';
  const key = (e: (typeof errors)[number]) => `${e.quantity} ${e.unit}`;
  const rows = [...new Map(errors.map((e) => [key(e), e])).entries()];
  const leads = [...new Set(errors.map((e) => e.lead_bucket))].sort((a, b) => a - b);
  return (
    <>
      <div className={css.scroll}>
        <table className={css.errors}>
          <caption>{t('forecasts.rmseBy')}</caption>
          <thead>
            <tr>
              <th scope="col">{t('forecasts.quantity')}</th>
              {leads.map((lead) => (
                <th key={lead} scope="col">
                  {t(`forecast.leads.${lead}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([k, one]) => (
              <tr key={k}>
                <th scope="row">
                  {nameOf(one.quantity)} {one.unit && <span>({formatUnit(one.unit)})</span>}
                </th>
                {leads.map((lead) => {
                  const e = errors.find((x) => key(x) === k && x.lead_bucket === lead);
                  return <td key={lead}>{e ? rough(e.rmse, lang) : '–'}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>{t('forecasts.rmseIs')}</p>
    </>
  );
}
