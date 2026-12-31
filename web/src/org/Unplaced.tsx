// The measuring places of which only the municipality is known: no map can show them, so they are named under it.
import './words';

import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { placeName } from '../placeName';
import { useOrgSensors, type OrgStation } from './api';
import { useOrg } from './context';
import css from './org.module.css';

export function Unplaced({ stations }: { stations: OrgStation[] }) {
  const { t, i18n } = useTranslation();
  const places = stations
    .filter((s) => s.lon == null || s.lat == null)
    .sort((a, b) => a.name.localeCompare(b.name, i18n.language, { numeric: true }));
  if (places.length === 0) return null;
  return (
    <p className={css.quiet}>
      {t('orgLocal.unplaced')}{' '}
      {places.map((s, i) => (
        <span key={s.entity_id}>
          {i > 0 && ', '}
          <Link to={`/entities/${s.entity_id}`}>{placeName(s.name, t)}</Link>
        </span>
      ))}
    </p>
  );
}

/** Those of the municipality, and of its neighbours when they are switched on. */
export function UnplacedHere() {
  const org = useOrg();
  const sensors = useOrgSensors(org.slug, org.neighbours.length > 0 ? 'around' : 'own');
  return <Unplaced stations={(sensors.data?.stations ?? []).filter((s) => s.municipality_id != null && org.ids.includes(s.municipality_id))} />;
}
