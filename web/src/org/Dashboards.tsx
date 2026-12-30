// The dashboards chosen for the organisation, in the order of its definition; those that the reader may not see are left out.
import { useTranslation } from 'react-i18next';

import { useDashboards } from '../api/queries';
import { Answer } from '../components/states';
import gallery from '../dashboard/gallery.module.css';
import { Picture } from '../dashboard/Picture';
import { Card } from '../pages/DashboardsPage';
import { useOrg } from './context';
import css from './org.module.css';

export function OrgDashboards() {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const list = useDashboards(i18n.language);
  return (
    <>
      <p className={css.lead}>{t('org.dashboards.lead')}</p>
      <Answer query={list}>
        {(answer) => {
          const items = org.dashboards.flatMap((slug) => answer.items.filter((d) => d.slug === slug));
          if (items.length === 0) return <p className={css.quiet}>{t('org.dashboards.none')}</p>;
          return (
            <ul className={gallery.cards}>
              {items.map((d) => (
                <Card key={d.slug} to={`/dashboards/${d.slug}`} title={d.title} about={d.about} draft={d.draft}>
                  <Picture slug={d.slug} quantities={d.quantities} category={d.category} />
                </Card>
              ))}
            </ul>
          );
        }}
      </Answer>
    </>
  );
}
