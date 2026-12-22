// The colours of earthquakes by magnitude, the same on every page.
import { useTranslation } from 'react-i18next';

import { QUAKE_EDGES, QUAKES } from '../../colours';
import css from './overview.module.css';

export function QuakeLegend() {
  const { t } = useTranslation();
  return (
    <ol className={css.legend} aria-label={t('overview.magnitude')}>
      <li className={css.legendUnit}>{t('overview.magnitude')}</li>
      {QUAKES.map((colour, i) => (
        <li key={colour}>
          <span className={css.dot} style={{ background: colour }} aria-hidden="true" />
          {i === 0 ? t('overview.under', { v: QUAKE_EDGES[0] }) : i === QUAKES.length - 1 ? `${QUAKE_EDGES[i - 1]}+` : `${QUAKE_EDGES[i - 1]}–${QUAKE_EDGES[i]}`}
        </li>
      ))}
    </ol>
  );
}
