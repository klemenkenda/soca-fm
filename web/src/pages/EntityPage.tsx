// One thing with a place: what it is, what is measured there and how it stands now, what it is
// tied to, and what happened near it.
import { Fragment, type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router';

import type { Schemas } from '../api/client';
import { useEntity, useEventsNear, useMe, useQuantities } from '../api/queries';
import { hasRole } from '../auth';
import { OfficialWarnings } from '../components/alerts/OfficialWarnings';
import { Attribution } from '../components/Attribution';
import { TypeWord } from '../components/map/PlantSign';
import { impossible, insteadOf } from '../components/possible';
import { SeriesChart } from '../components/SeriesChart';
import { Answer } from '../components/states';
import { WaterFacts } from '../components/WaterFacts';
import { WaterToday } from '../components/WaterToday';
import {
  ageSeconds,
  formatAge,
  formatInstant,
  formatNumber,
  formatPeriod,
  formatTime,
  formatUnit,
  plainCode,
  seriesLabel,
} from '../format';
import { useNow } from '../hooks';
import { placeName } from '../placeName';
import css from './page.module.css';

type SeriesWithLatest = Schemas['SeriesWithLatest'];

/** More series of one quantity than this stand behind one line: the currents of a buoy, metre by metre. */
const FOLD = 12;
/** What has sent nothing for so long, while the place still reports, is not the chart to begin with. */
const STOPPED_MS = 7 * 86_400_000;
/** A dashboard made for one source's place says more than its list. */
const DASHBOARDS: Record<string, string> = { nib_buoy: 'buoy-vida' };

/** Newest and finest first: the series a person most likely wants is the first of its quantity. */
function byUse(a: SeriesWithLatest, b: SeriesWithLatest): number {
  return (b.last_ts ?? '').localeCompare(a.last_ts ?? '') || (a.period_s ?? 0) - (b.period_s ?? 0);
}

/** A long list behind one line that says how many there are and from when the newest is. */
function Folded({ list, children }: { list: SeriesWithLatest[]; children: ReactNode }) {
  const { t, i18n } = useTranslation();
  if (list.length <= FOLD) return children;
  const last = list[0]?.last_ts;
  return (
    <details>
      <summary>
        {t('entity.folded', { count: list.length })}
        {last && ` ${t('entity.foldedLast', { time: formatTime(last, i18n.language) })}`}
      </summary>
      {children}
    </details>
  );
}

function Nearby({ lon, lat }: { lon: number; lat: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  // about 8 km each way at this latitude
  const bbox = [lon - 0.1, lat - 0.07, lon + 0.1, lat + 0.07].map((x) => x.toFixed(4)).join(',');
  const events = useEventsNear(bbox);
  return (
    <section className={css.section}>
      <h2>{t('entity.nearby')}</h2>
      <Answer query={events} isEmpty={(page) => page.items.length === 0}>
        {(page) => (
          <>
            <div className={css.scroll}>
              <table className={css.table}>
                <thead>
                  <tr>
                    <th>{t('event.type')}</th>
                    <th>{t('event.start')}</th>
                    <th className={css.num}>{t('event.magnitude')}</th>
                  </tr>
                </thead>
                <tbody>
                  {page.items.map((event) => (
                    <tr key={event.event_id}>
                      <td>{t(`eventType.${event.type}`, { defaultValue: plainCode(event.type) })}</td>
                      <td>{formatTime(event.t_start, lang)}</td>
                      <td className={css.num}>{event.magnitude == null ? '' : formatNumber(event.magnitude, lang)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Attribution credits={page.attribution} />
          </>
        )}
      </Answer>
    </section>
  );
}

export function EntityPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const id = Number(useParams().id);
  const entity = useEntity(id, lang);
  const quantities = useQuantities(lang);
  const me = useMe();
  const now = useNow();
  const [chosen, setChosen] = useState<number | null>(null);

  return (
    <>
      {hasRole(me.data, 'viewer') && (
        <p className={css.crumbs}>
          <Link to="/catalogue">{t('catalogue.title')}</Link>
        </p>
      )}
      <Answer query={entity}>
        {(data) => {
          const groups = new Map<string, SeriesWithLatest[]>();
          for (const series of [...data.series].sort(byUse)) {
            const code = series.quantity ?? series.variable ?? '';
            groups.set(code, [...(groups.get(code) ?? []), series]);
          }
          // what we calculate for the lake has names in both languages
          const ours = (variable?: string | null) =>
            data.attrs.water_today === true ? t(`waterToday.series.${variable}`, { defaultValue: '' }) : '';
          const name = (code: string) => quantities.data?.get(code)?.name ?? plainCode(code);
          // by where it is measured, the air first, then by name
          const setting = (code: string) => quantities.data?.get(code)?.setting ?? '';
          const ordered = [...groups].sort(
            ([a], [b]) =>
              Number(setting(b) === 'air') - Number(setting(a) === 'air') ||
              setting(a).localeCompare(setting(b)) ||
              name(a).localeCompare(name(b), lang),
          );
          const settings = new Set(ordered.map(([code]) => setting(code)));
          const last = (list: SeriesWithLatest[]) => Date.parse(list[0]?.last_ts ?? '') || 0;
          const newest = Math.max(...ordered.map(([, list]) => last(list)));
          const first = ordered.find(([, list]) => newest - last(list) < STOPPED_MS) ?? ordered[0];
          const open = chosen ?? first?.[1][0]?.series_id ?? null;
          const board = data.attrs.water_today === true ? 'lake-cerknica' : data.series.map((series) => DASHBOARDS[series.source]).find(Boolean);
          return (
            <>
              <h1>{placeName(data.name, t)}</h1>
              <OfficialWarnings at={data} />
              {board && (
                <p>
                  <Link to={`/dashboards/${board}`}>{t(`entity.dashboard.${board}`)}</Link>
                </p>
              )}
              <dl className={css.facts}>
                <dt>{t('entity.type')}</dt>
                <dd>
                  <TypeWord type={data.type} kind={data.plant_kind} />
                </dd>
                {data.power_mw != null && (
                  <>
                    <dt>{t('entityMap.fact.power')}</dt>
                    <dd>
                      {t('entityMap.megawatts', { n: formatNumber(data.power_mw, lang, 3) })}
                      {data.power_source && ` (${data.power_source})`}
                    </dd>
                  </>
                )}
                {data.lat != null && data.lon != null && (
                  <>
                    <dt>{t('entity.position')}</dt>
                    <dd>
                      {`${formatNumber(data.lat, lang, 5)}° N, ${formatNumber(data.lon, lang, 5)}° E`}
                      {data.elevation_m != null && `, ${formatNumber(data.elevation_m, lang, 0)} m`}{' '}
                      <span className={css.chip} data-level={data.geom_quality === 'exact' ? 'ok' : 'warning'}>
                        {t(`geomQuality.${data.geom_quality}`)}
                      </span>{' '}
                      <Link to={`/map?place=${data.entity_id}`}>{t('explore.onMap')}</Link>
                    </dd>
                  </>
                )}
                {typeof data.attrs.water_body === 'string' && data.attrs.water_body && (
                  <>
                    <dt>{t('entity.water')}</dt>
                    <dd>{data.attrs.water_body}</dd>
                  </>
                )}
                <WaterFacts type={data.type} attrs={data.attrs} />
                <WaterToday data={data} />
                {typeof data.attrs.country === 'string' && data.attrs.country !== 'SI' && (
                  <>
                    <dt>{t('entity.country')}</dt>
                    <dd>{new Intl.DisplayNames([lang], { type: 'region' }).of(data.attrs.country)}</dd>
                  </>
                )}
                {data.xrefs.length > 0 && (
                  <>
                    <dt>{t('entity.codes')}</dt>
                    <dd>{data.xrefs.map((x) => `${x.scheme} ${x.code}`).join(', ')}</dd>
                  </>
                )}
                {data.relations.length > 0 && (
                  <>
                    <dt>{t('entity.relations')}</dt>
                    <dd>
                      {data.relations.map((relation, i) => (
                        <span key={`${relation.type}-${relation.direction}-${relation.entity_id}`}>
                          {i > 0 && '; '}
                          {t(`relation.${relation.type}.${relation.direction}`, {
                            defaultValue: plainCode(relation.type),
                          })}{' '}
                          <Link to={`/entities/${relation.entity_id}`}>{placeName(relation.name, t)}</Link>
                        </span>
                      ))}
                    </dd>
                  </>
                )}
              </dl>

              <section className={css.section}>
                <h2>{t('entity.series')}</h2>
                {ordered.length === 0 && <p className={css.hint}>{t('entity.noSeries')}</p>}
                {ordered.map(([code, list], i) => (
                  <Fragment key={code}>
                    {settings.size > 1 && setting(code) !== (i > 0 ? setting(ordered[i - 1]![0]) : null) && (
                      <h3 className={css.setting}>
                        {t(`setting.${setting(code) || 'other'}`, { defaultValue: plainCode(setting(code)) })}
                      </h3>
                    )}
                    <div className={css.card}>
                    <div className={css.group} style={{ marginTop: 0 }}>
                      <h3>{name(code)}</h3>
                    </div>
                    <Folded list={list}>
                      <div className={css.scroll}>
                        <table className={css.table}>
                          <tbody>
                            {list.map((series) => {
                              const unit = formatUnit(series.unit);
                              const latest = series.latest;
                              const how =
                                t(`statistic.${series.statistic}`, { defaultValue: plainCode(series.statistic) }) +
                                (series.period_s ? `, ${formatPeriod(series.period_s)}` : '');
                              const from = series.variable ? `${series.variable} (${series.source})` : series.source;
                              return (
                                <tr key={series.series_id}>
                                  <td>
                                    <Link to={`/series/${series.series_id}`}>{ours(series.variable) || seriesLabel(series, how)}</Link>
                                    <span className={css.sub}>{series.name?.trim() ? `${how} · ${from}` : from}</span>
                                  </td>
                                  <td className={css.num}>
                                    {latest?.value == null
                                      ? t(latest ? 'possible.invalid' : 'state.noData')
                                      : impossible(latest.value, series.unit, quantities.data?.get(series.quantity ?? ''))
                                        ? t(insteadOf(series.quantity))
                                        : `${formatNumber(latest.value, lang, 3)}${unit ? ` ${unit}` : ''}`}
                                    {latest && (
                                      <span className={css.sub}>
                                        {t('value.asOf', {
                                          time: formatInstant(latest.ts, lang, series.time_label),
                                          age: formatAge(ageSeconds(latest.ts, now), lang),
                                        })}
                                      </span>
                                    )}
                                  </td>
                                  <td className={css.num}>
                                    <button
                                      type="button"
                                      className={css.button}
                                      aria-pressed={open === series.series_id}
                                      onClick={() => setChosen(series.series_id)}
                                    >
                                      {t('entity.chart')}
                                    </button>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </Folded>
                    {list.some((series) => series.series_id === open) && (
                      <div style={{ marginTop: 14 }}>
                        <SeriesChart
                          key={open}
                          series={list.find((series) => series.series_id === open)!}
                          label={`${placeName(data.name, t)}: ${name(code)}`}
                        />
                      </div>
                    )}
                  </div>
                  </Fragment>
                ))}
              </section>

              {data.lat != null && data.lon != null && <Nearby lon={data.lon} lat={data.lat} />}
              <Attribution credits={data.attribution} />
            </>
          );
        }}
      </Answer>
    </>
  );
}
