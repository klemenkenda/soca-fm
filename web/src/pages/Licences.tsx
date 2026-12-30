// Whose the data are and on what terms: every source the reader may see. The board, which has no room for credits,
// leads here.
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { useMe, useSources } from '../api/queries';
import { hasRole } from '../auth';
import { creditOf } from '../components/Attribution';
import { Originals } from '../components/Originals';
import { Answer } from '../components/states';
import css from './page.module.css';

const isWeb = (url: string | null | undefined): url is string => !!url && /^https?:\/\//i.test(url);

/** A credit that sends its reader to this page for the DOIs: here they stand right below it. */
const here = (credit: string, listed: boolean) => (listed ? credit.replace('on the page Data and licences', 'listed below') : credit);

/** The rules' own events are ours: there is nobody to credit. */
const OWN = 'soca_rules';

export function Licences() {
  const { t, i18n } = useTranslation();
  const sources = useSources(i18n.language);
  const insider = hasRole(useMe().data, 'viewer'); // the pages of the sources need a login
  return (
    <>
      <h1>{t('licences.title')}</h1>
      <p className={css.lead}>{t('licences.lead')}</p>
      <Answer query={sources}>
        {(page) => (
          <div className={css.scroll}>
            <table className={`${css.table} ${css.stacked}`}>
              <thead>
                <tr>
                  <th>{t('licences.source')}</th>
                  <th>{t('licences.credit')}</th>
                  <th>{t('licences.licence')}</th>
                </tr>
              </thead>
              <tbody>
                {page.items.filter((s) => s.name !== OWN).map((s) => (
                  <tr key={s.name}>
                    <td>
                      {insider ? <Link to={`/catalogue/sources/${s.name}`}>{s.title}</Link> : s.title}
                      {s.publisher && <span className={css.sub}>{s.publisher}</span>}
                    </td>
                    <td className={css.credit} data-head={t('licences.credit')}>
                      {here(creditOf(s), !!s.citations?.length)}
                      {!!s.citations?.length && ( // an older API or a page left open has no list
                        <details>
                          <summary>{t('licences.cited', { count: s.citations.length })}</summary>
                          <ul>
                            {s.citations.map((c) => (
                              <li key={c.doi ?? c.text}>
                                {c.text}{' '}
                                {c.doi ? (
                                  <a href={`https://doi.org/${c.doi}`} rel="noreferrer noopener" target="_blank">
                                    {c.doi}
                                  </a>
                                ) : (
                                  t('licences.noDoi')
                                )}
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                      {!!s.originals?.length && (
                        <details>
                          <summary>{t('source.originals')}</summary>
                          <Originals files={s.originals} />
                        </details>
                      )}
                    </td>
                    <td data-head={t('licences.licence')}>
                      {s.licence ?? t('licences.none')}
                      {isWeb(s.licence_url) && (
                        <span className={css.sub}>
                          <a href={s.licence_url} rel="noreferrer noopener" target="_blank">
                            {t('licences.terms')}
                          </a>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Answer>
    </>
  );
}
