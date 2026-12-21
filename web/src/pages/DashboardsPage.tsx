// The dashboards the reader may see, and the way to a new one for those who may make it.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useDashboards } from '../api/queries';
import { Answer } from '../components/states';
import { formatTime } from '../format';
import css from './page.module.css';

export function DashboardsPage() {
  const { t, i18n } = useTranslation();
  const list = useDashboards(i18n.language);
  return (
    <>
      <h1>{t('dashboard.title')}</h1>
      <p className={css.lead}>{t('dashboard.lead')}</p>
      <Answer query={list}>
        {(page) => (
          <>
            {page.may_create && (
              <p>
                <Link to="/dashboards/new">{t('dashboard.new')}</Link>
              </p>
            )}
            {page.items.length === 0 ? (
              <p className={css.hint}>{t('dashboard.none')}</p>
            ) : (
              <div className={css.scroll}>
                <table className={css.table}>
                  <tbody>
                    {page.items.map((d) => (
                      <tr key={d.slug}>
                        <td>
                          <Link to={`/dashboards/${d.slug}`}>{d.title}</Link>
                          <span className={css.sub}>
                            {t('dashboard.updated', { time: formatTime(d.updated_at, i18n.language) })}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </Answer>
    </>
  );
}
