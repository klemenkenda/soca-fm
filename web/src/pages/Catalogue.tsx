// The catalogue: what data there is and whose it is, and a search over stations and series.
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router';

import { useEntitySearch, useSeriesList, useSources } from '../api/queries';
import { SeriesTable } from '../components/SeriesTable';
import { Answer } from '../components/states';
import { formatDay, formatNumber, plainCode } from '../format';
import css from './page.module.css';

export function Catalogue() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [params, setParams] = useSearchParams();
  const q = (params.get('q') ?? '').trim();
  const [typed, setTyped] = useState(q);
  const sources = useSources(lang);
  const searching = q.length >= 2;
  const entities = useEntitySearch(q, lang);
  const series = useSeriesList({ q }, searching);

  const search = (event: FormEvent) => {
    event.preventDefault();
    setParams(typed.trim() ? { q: typed.trim() } : {});
  };

  return (
    <>
      <h1>{t('catalogue.title')}</h1>
      <p className={css.lead}>{t('catalogue.lead')}</p>
      <form className={css.search} role="search" onSubmit={search}>
        <input
          type="search"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          aria-label={t('catalogue.searchLabel')}
          placeholder={t('catalogue.searchHint')}
        />
        <button type="submit" className={css.button}>
          {t('catalogue.search')}
        </button>
      </form>
      {q.length === 1 && <p className={css.hint}>{t('catalogue.tooShort')}</p>}

      {searching ? (
        <>
          <section className={css.section}>
            <h2>{t('catalogue.places')}</h2>
            <Answer query={entities} isEmpty={(page) => page.items.length === 0}>
              {(page) => (
                <div className={css.scroll}>
                  <table className={css.table}>
                    <thead>
                      <tr>
                        <th>{t('entity.name')}</th>
                        <th>{t('entity.type')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {page.items.map((entity) => (
                        <tr key={entity.entity_id}>
                          <td>
                            <Link to={`/entities/${entity.entity_id}`}>{entity.name}</Link>
                          </td>
                          <td>{t(`entityType.${entity.type}`, { defaultValue: plainCode(entity.type) })}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Answer>
          </section>
          <section className={css.section}>
            <h2>{t('catalogue.seriesByKey')}</h2>
            <SeriesTable list={series} />
          </section>
        </>
      ) : (
        <section className={css.section}>
          <h2>{t('catalogue.sources')}</h2>
          <Answer query={sources} isEmpty={(page) => page.items.length === 0}>
            {(page) => (
              <div className={css.scroll}>
                <table className={css.table}>
                  <thead>
                    <tr>
                      <th>{t('source.title')}</th>
                      <th>{t('source.domain')}</th>
                      <th>{t('source.coverage')}</th>
                      <th className={css.num}>{t('source.series')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {page.items.map((source) => (
                      <tr key={source.name}>
                        <td>
                          <Link to={`/catalogue/sources/${encodeURIComponent(source.name)}`}>{source.title}</Link>
                          <span className={css.sub}>{source.publisher}</span>
                        </td>
                        <td>{t(`domain.${source.domain}`, { defaultValue: plainCode(source.domain) })}</td>
                        <td>
                          {source.first_ts && source.last_ts
                            ? `${formatDay(source.first_ts, lang)} – ${formatDay(source.last_ts, lang)}`
                            : t('state.noData')}
                        </td>
                        <td className={css.num}>{formatNumber(source.n_series, lang)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Answer>
        </section>
      )}
    </>
  );
}
