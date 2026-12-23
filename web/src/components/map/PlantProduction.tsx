// Whether we have what a power plant produces, and where to look instead (D-175).
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import type { Schemas } from '../../api/client';
import { useMe, useSeriesList } from '../../api/queries';
import css from './map.module.css';

const PRODUCTION = new Set(['electric_generation', 'electric_power', 'electric_energy']);
/** What all plants of a kind in the country produce together. */
const COUNTRY: Record<string, string> = {
  solar: 'ec:si:public_power:solar',
  wind: 'ec:si:public_power:wind_onshore',
  hydro: 'ec:si:public_power:hydro_run_of_river',
};

type Plant = Pick<Schemas['EntityDetail'], 'plant_kind' | 'series'>;

/** Nothing for a plant whose production is shown. Else a line that says so. Who does not see everything reads the
 * same words at every plant, so they do not tell where there is something hidden. */
export function PlantProduction({ data }: { data: Plant }) {
  const { t } = useTranslation();
  const me = useMe();
  const kind = data.plant_kind;
  const silent = !!kind && !data.series.some((s) => PRODUCTION.has(s.quantity ?? ''));
  const key = kind ? COUNTRY[kind] : undefined;
  const country = useSeriesList({ q: key }, silent && !!key);
  if (!silent || !me.data) return null;
  const whole = country.data?.pages[0]?.items.find((s) => s.key === key);
  return (
    <p className={css.hint}>
      {t(me.data.sees_everything ? 'entity.plant.none' : 'entity.plant.noneSeen')}
      {whole && (
        <>
          {' '}
          <Link to={`/series/${whole.series_id}`}>{t(`entity.plant.country.${kind}`)}</Link>
        </>
      )}
    </p>
  );
}
