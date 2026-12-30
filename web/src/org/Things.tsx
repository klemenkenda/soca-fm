// A measuring place, or another thing, and a series within the portal: the pages of the whole site, whose links stay
// here. The way back is the first page, for the catalogue is not a part of a portal.
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { Link } from '../components/Link';
import { EntityPage } from '../pages/EntityPage';
import { SeriesPage } from '../pages/SeriesPage';
import { useOrg } from './context';

function Back() {
  const { t } = useTranslation();
  return <Link to={`/org/${encodeURIComponent(useOrg().slug)}`}>{t('org.nav.overview')}</Link>;
}

/** Of another thing it is another page: which chart was open there says nothing here. */
export function OrgEntity() {
  return <EntityPage key={useParams().id} crumb={<Back />} />;
}

export function OrgSeries() {
  return <SeriesPage key={useParams().id} crumb={<Back />} />;
}
