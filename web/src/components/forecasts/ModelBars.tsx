// R² of all models of a group by prediction horizon, on the same forecasts: the figure of the forecasts page and of
// the page of a model.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useForecastModel, type ForecastModel } from '../../api/queries';
import { formatNumber } from '../../format';
import { HorizonBars } from './HorizonBars';

type Scores = ForecastModel['groups'][number]['models'];

/** The colours of Okabe and Ito, which people with any colour vision tell apart. A model has the same on every page. */
const COLOUR: Record<string, string> = {
  persistence: '#e69f00',
  seasonal_naive: '#cc79a7',
  chronos2: '#0072b2',
  chronos2_nwp: '#009e73',
  chronos2_runoff: '#56b4e9',
  river_mix: '#d55e00',
  groundwater_mix: '#d55e00',
  lake_level: '#d55e00',
  water_temp: '#d55e00',
};
const ORDER = Object.keys(COLOUR);

export function ModelBars({ scores, own }: { scores: Scores; own: string }) {
  const { t, i18n } = useTranslation();
  const names = [...new Set(scores.filter((m) => m.r2 != null).map((m) => m.model))].sort(
    (a, b) => ORDER.indexOf(a) - ORDER.indexOf(b),
  );
  if (names.length === 0) return null;
  return (
    <HorizonBars
      title={t('forecasts.r2Title')}
      axis="R²"
      format={(v) => formatNumber(v, i18n.language, 2)}
      sets={names.map((n) => {
        const name = t(`forecast.model.${n}`, { defaultValue: n });
        return {
          key: n,
          name,
          colour: COLOUR[n] ?? 'var(--dim)',
          label: n === own ? <b>{name}</b> : <Link to={`/forecasts/models/${encodeURIComponent(n)}`}>{name}</Link>,
          points: scores.filter((m) => m.model === n && m.r2 != null).map((m) => ({ lead: m.lead_bucket, value: m.r2! })),
        };
      })}
    />
  );
}

/** The same for a group whose model is known by name. */
export function GroupModels({ group, model }: { group: string; model: string }) {
  const { t } = useTranslation();
  const scores = useForecastModel(model).data?.groups.find((g) => g.id === group)?.models ?? [];
  if (!scores.some((m) => m.r2 != null)) return null;
  return (
    <>
      <ModelBars scores={scores} own={model} />
      <p>{t('forecasts.r2Is')}</p>
    </>
  );
}
