// The catalogue: what data there is, followed from a field through a quantity and a source to the
// variables, with the series that match and, for those who may, the download of them as Parquet.
import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router';

import {
  downloadUrl,
  useCatalogue,
  useEntitySearch,
  useMe,
  useQuantities,
  useSeries,
  useSeriesList,
  useSources,
} from '../api/queries';
import { withoutSeries } from '../components/catalogue/noSeries';
import { Flow, Legend, type Dim, type Selection } from '../components/catalogue/Flow';
import { colourOf, familyOf } from '../components/catalogue/fields';
import flow from '../components/catalogue/catalogue.module.css';
import { Download } from '../components/Download';
import { Explore } from '../components/explore/Explore';
import { SeriesTable } from '../components/SeriesTable';
import { Answer } from '../components/states';
import { shortLicence, unnamedLicence } from '../components/Attribution';
import { TypeWord } from '../components/map/PlantSign';
import { formatCount, formatDay, formatNumber, plainCode } from '../format';
import { Icon } from '../shell/icons';
import { placeName } from '../placeName';
import css from './page.module.css';

const upper = (word: string) => word.charAt(0).toLocaleUpperCase() + word.slice(1);
const DIMS: Dim[] = ['domain', 'quantity', 'source', 'variable'];

/** The licence of a source in a few words, in the language of the page. */
function licenceOf(t: TFunction, licence: string | null | undefined): string {
  const unnamed = licence ? unnamedLicence(licence) : 'none';
  if (unnamed) return t(unnamed === 'none' ? 'source.noLicence' : 'source.licencePerSet');
  return shortLicence(licence!);
}

export function Catalogue() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [params, setParams] = useSearchParams();
  const q = (params.get('q') ?? '').trim();
  const selection: Selection = Object.fromEntries(DIMS.flatMap((d) => (params.get(d) ? [[d, params.get(d)!]] : [])));
  const [typed, setTyped] = useState(q);
  const searching = q.length >= 2;

  const catalogue = useCatalogue({
    q: searching ? q : undefined,
    source: selection.source,
    quantity: selection.source ? selection.quantity : undefined,
  });
  const sources = useSources(lang);
  const quantities = useQuantities(lang);
  const me = useMe();
  const entities = useEntitySearch(q, lang);
  const filter = { ...selection, q: searching ? q : undefined };
  const chosen = searching || Object.keys(selection).length > 0;
  const series = useSeriesList(filter, chosen);
  // a series chosen in the list is looked at below it; the choice is in the address, to be shared
  const picked = params.get('series') ? Number(params.get('series')) : null;
  const pickedSeries = useSeries(picked ?? 0, picked != null);
  const explore = useRef<HTMLDivElement>(null);
  const choose = (id: number | null) =>
    setParams(
      (before) => {
        const p = new URLSearchParams(before);
        if (id == null || p.get('series') === String(id)) p.delete('series');
        else p.set('series', String(id));
        return p;
      },
      { replace: true },
    );
  useEffect(() => {
    if (pickedSeries.data) explore.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
  }, [pickedSeries.data]);

  // the search follows typing after a short pause, and keeps the choices made in the graph
  useEffect(() => {
    const id = window.setTimeout(() => {
      const next = typed.trim();
      if (next === q) return;
      setParams(
        (before) => {
          const p = new URLSearchParams(before);
          if (next) p.set('q', next);
          else p.delete('q');
          return p;
        },
        { replace: true },
      );
    }, 300);
    return () => window.clearTimeout(id);
  }, [typed, q, setParams]);

  const label = useCallback(
    (dim: Dim, key: string): string => {
      if (dim === 'domain') return upper(t(`domain.${key}`, { defaultValue: plainCode(key) }));
      if (dim === 'quantity')
        return key === '-' ? t('catalogue.noQuantity') : (quantities.data?.get(key)?.name ?? plainCode(key));
      if (dim === 'source') return sources.data?.items.find((s) => s.name === key)?.title ?? key;
      return key === '-' ? t('catalogue.noVariable') : key;
    },
    [t, quantities.data, sources.data],
  );

  const pick = (dim: Dim, key: string) =>
    setParams((before) => {
      const p = new URLSearchParams(before);
      if (p.get(dim) === key) p.delete(dim);
      else p.set(dim, key);
      if (dim === 'source' && p.get('source') !== key) p.delete('variable'); // a variable belongs to its source
      if (dim === 'source' && p.get('source') === key) p.delete('variable');
      return p;
    });

  const clear = () => {
    setTyped('');
    setParams({});
  };

  const groups = catalogue.data?.groups ?? [];
  const inSelection = groups.filter((g) =>
    (['domain', 'quantity', 'source'] as const).every((d) => !selection[d] || g[d] === selection[d]),
  );
  const variable = selection.variable
    ? catalogue.data?.variables?.find((v) => v.variable === selection.variable)
    : undefined;
  const nSeries = variable ? variable.n_series : inSelection.reduce((sum, g) => sum + g.n_series, 0);
  const nObs = variable ? variable.n_obs : inSelection.reduce((sum, g) => sum + g.n_obs, 0);
  const nSources = new Set(inSelection.map((g) => g.source)).size;
  const nQuantities = new Set(inSelection.map((g) => g.quantity)).size;

  return (
    <>
      <h1>{t('catalogue.title')}</h1>
      <p className={css.lead}>{t('catalogue.lead')}</p>

      <div className={flow.top}>
        <input
          type="search"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          aria-label={t('catalogue.searchLabel')}
          placeholder={t('catalogue.searchHint')}
        />
        <div className={flow.chips} aria-label={t('catalogue.choices')}>
          {DIMS.filter((d) => selection[d]).map((d) => (
            <button
              key={d}
              type="button"
              className={flow.chip}
              onClick={() => pick(d, selection[d]!)}
              title={t('catalogue.remove')}
            >
              <b>{t(`catalogue.dim.${d}`)}</b> {label(d, selection[d]!)} <span aria-hidden="true">×</span>
            </button>
          ))}
          {chosen && (
            <button type="button" className={`${flow.chip} ${flow.chipPlain}`} onClick={clear}>
              {t('catalogue.clear')}
            </button>
          )}
        </div>
      </div>
      {q.length === 1 && <p className={css.hint}>{t('catalogue.tooShort')}</p>}

      <dl className={flow.tiles}>
        <div className={flow.tile}>
          <dt>
            <Icon name="forecast" size={16} /> {t('catalogue.tile.series')}
          </dt>
          <dd title={formatNumber(nSeries, lang)}>{formatCount(nSeries, lang)}</dd>
        </div>
        <div className={flow.tile}>
          <dt>
            <Icon name="status" size={16} /> {t('catalogue.tile.values')}
          </dt>
          <dd title={formatNumber(nObs, lang)}>{formatCount(nObs, lang)}</dd>
        </div>
        <div className={flow.tile}>
          <dt>
            <Icon name="objects" size={16} /> {t('catalogue.tile.quantities')}
          </dt>
          <dd>{formatNumber(nQuantities, lang)}</dd>
        </div>
        <div className={flow.tile}>
          <dt>
            <Icon name="catalogue" size={16} /> {t('catalogue.tile.sources')}
          </dt>
          <dd>{formatNumber(nSources, lang)}</dd>
        </div>
      </dl>

      <Answer query={catalogue} isEmpty={(data) => data.groups.length === 0}>
        {(data) => (
          <div className={flow.wrap}>
            <Legend groups={data.groups} />
            <Flow
              groups={data.groups}
              variables={selection.source ? data.variables : null}
              nVariables={data.n_variables}
              selection={selection}
              label={label}
              onPick={pick}
            />
          </div>
        )}
      </Answer>

      {chosen && (
        <>
          <div className={flow.actions}>
            <h2>{t('catalogue.matching')}</h2>
            {me.data?.may_download && nSeries > 0 && (
              <Download
                className={flow.download}
                href={downloadUrl(filter)}
                sources={variable && selection.source ? [selection.source] : inSelection.map((g) => g.source)}
              >
                {t('catalogue.download')}{' '}
                <small>
                  {t('catalogue.downloadSize', {
                    series: formatNumber(nSeries, lang),
                    values: formatCount(nObs, lang),
                  })}
                </small>
              </Download>
            )}
          </div>
          <p className={css.hint}>{t('explore.hint')}</p>
          <SeriesTable list={series} picked={picked} onPick={(s) => choose(s.series_id)} />
          <div ref={explore}>
            {picked != null && pickedSeries.data && (
              <Explore key={picked} series={pickedSeries.data} onClose={() => choose(null)} />
            )}
          </div>
          {searching && (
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
                              <Link to={`/entities/${entity.entity_id}`}>{placeName(entity.name, t)}</Link>
                            </td>
                            <td>
                              <TypeWord type={entity.type} kind={entity.plant_kind} />
                            </td>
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
      )}

      {!chosen && (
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
                      <th>{t('source.licence')}</th>
                      <th>{t('source.coverage')}</th>
                      <th className={css.num}>{t('source.series')}</th>
                      <th className={css.num}>{t('series.values')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...page.items]
                      .sort((a, b) => b.n_obs - a.n_obs)
                      .map((source) => (
                        <tr key={source.name}>
                          <td>
                            <Link to={`/catalogue/sources/${encodeURIComponent(source.name)}`}>{source.title}</Link>
                            <span className={css.sub}>{source.publisher}</span>
                          </td>
                          <td>
                            <span
                              className={flow.dot}
                              style={{ '--c': colourOf(familyOf(source.domain)) } as CSSProperties}
                              aria-hidden="true"
                            />

                            {upper(t(`domain.${source.domain}`, { defaultValue: plainCode(source.domain) }))}
                          </td>
                          <td title={source.licence ?? undefined}>
                            {licenceOf(t, source.licence)}
                          </td>
                          <td>
                            {source.first_ts && source.last_ts
                              ? `${formatDay(source.first_ts, lang)} – ${formatDay(source.last_ts, lang)}`
                              : withoutSeries(source)
                                ? t(`source.withoutShort.${withoutSeries(source)}`)
                                : t('state.noData')}
                          </td>
                          <td className={css.num}>{formatNumber(source.n_series, lang)}</td>
                          <td className={css.num}>{formatCount(source.n_obs, lang)}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            )}
          </Answer>
        </section>
      )}

      {selection.source && (
        <p className={css.more}>
          <Link to={`/catalogue/sources/${encodeURIComponent(selection.source)}`}>
            {t('catalogue.toSource', {
              source: label('source', selection.source),
            })}
          </Link>
        </p>
      )}
    </>
  );
}
