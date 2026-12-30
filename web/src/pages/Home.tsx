// The first page: Slovenia now, and for the members of an organisation its portal instead. Operators and admins look
// after the whole, so theirs stays.
import { useTranslation } from 'react-i18next';
import { Navigate } from 'react-router';

import { useMe } from '../api/queries';
import { hasRole } from '../auth';
import { Link } from '../components/Link';
import { Loading } from '../components/states';
import { Overview } from './Overview';

export function Home() {
  const { t } = useTranslation();
  const me = useMe();
  if (me.isPending) return <Loading />; // a member must not see the country first
  const orgs = me.data && !me.data.anonymous && !hasRole(me.data, 'operator') ? (me.data.orgs ?? []) : [];
  const at = (slug: string) => `/org/${encodeURIComponent(slug)}`;
  if (orgs.length === 1) return <Navigate to={at(orgs[0]!.slug)} replace />;
  if (orgs.length === 0) return <Overview />;
  return (
    <>
      <h1>{t('nav.choose')}</h1>
      <ul>
        {orgs.map((org) => (
          <li key={org.slug}>
            <Link to={at(org.slug)}>{org.title}</Link>
          </li>
        ))}
      </ul>
    </>
  );
}
