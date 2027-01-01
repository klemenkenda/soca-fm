// Everything that is forecast: a group at a time (rivers, air ...), how fresh and how good its model
// is, and for every series what is measured now, what is expected and how good such forecasts were.
import { useMemo, useState, type CSSProperties, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link } from '../components/Link';
import {
  useForecastCurves,
  useForecastGroups,
  useForecastSeries,
  useMe,
  useQuantities,
  useStatus,
  type ForecastGroup,
  type ForecastSeriesItem,
  type Within,
} from '../api/queries';
import { hasRole } from '../auth';
import { OfficialWarnings } from '../components/alerts/OfficialWarnings';
import type { OfficialHazard } from '../components/board/official';
import { Expected } from '../components/alerts/Expected';
import { Attribution } from '../components/Attribution';
import { Answer, NoData } from '../components/states';
import { rough } from '../components/forecasts/HorizonBars';
import { GroupModels } from '../components/forecasts/ModelBars';
import { DepthPairs, inOrder, isDepth, Wells, type Order } from '../components/forecasts/Wells';
import { SmallCurve, endOf } from '../components/status/SmallCurve';
import { StateIcon } from '../components/status/StateIcon';
import css from '../components/status/status.module.css';
import { formatDuration, formatNumber, formatTime, formatUnit, formatValue, plainCode, seriesLabel, shownUnit, shownValue } from '../format';
import { r2Text } from '../components/r2';
import page from './page.module.css';

/** ARSO's warnings that speak of what a group forecasts. */
const HAZARDS_OF: Record<string, OfficialHazard[]> = { rivers: ['flood', 'rain'], sea: ['coast', 'flood', 'wind'] };

export function ForecastsPage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const groups = useForecastGroups();
  const status = useStatus(hasRole(useMe().data, 'viewer')); // asked more often than the groups: the state is from here
  return (
    <>
      <h1>{t('forecasts.title')}</h1>
      <p className={page.lead}>{t('forecasts.lead')}</p>
      <Answer query={groups} isEmpty={(data) => data.items.length === 0}>
        {(data) => {
          const group = data.items.find((g) => g.id === params.get('group')) ?? data.items[0]!;
          return (
            <>
              <div className={css.choice} role="group" aria-label={t('forecasts.groups')}>
                {data.items.map((g) => (
                  <button
                    key={g.id}
                    type="button"
                    aria-pressed={g.id === group.id}
                    onClick={() => setParams({ group: g.id }, { replace: true })}
                  >
                    <StateIcon state={status.data?.forecasts.find((f) => f.id === g.id)?.state ?? g.state} size={18} />
                    {t(`forecasts.group.${g.id}`, { defaultValue: g.title })}
                  </button>
                ))}
              </div>
              {HAZARDS_OF[group.id] && <OfficialWarnings hazards={HAZARDS_OF[group.id]} />}
              <div className={css.expected}>
                <Expected group={group.id} most={30} />
              </div>
              <GroupFacts group={group} />
              <GroupSeries key={group.id} group={group.id} daily={group.step_s >= 86400} />
            </>
          );
        }}
      </Answer>
    </>
  );
}

/** The model of a group, its newest run and its accuracy, in words. Also in the panel of the first page. */
export function GroupFacts({ group }: { group: ForecastGroup }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  return (
    <section className={css.facts} aria-label={t('forecasts.about')}>
      <p>
        {t('forecasts.run', {
          count: group.n_series,
          n: formatNumber(group.n_series, lang),
          horizon: formatDuration(group.horizon_s, lang),
          every: formatDuration(group.every_s ?? 0, lang),
        })}{' '}
        {group.last ? t('forecasts.newest', { time: formatTime(group.last, lang) }) : t('forecasts.noRun')}
      </p>
      <p>
        {t('forecasts.model')}{' '}
        <Link to={`/forecasts/models/${encodeURIComponent(group.model)}`}>
          {t(`forecast.model.${group.model}`, { defaultValue: group.model })}
        </Link>
        {'. '}
        {t(`forecast.modelShort.${group.model}`, { defaultValue: '' })}
      </p>
      <GroupModels group={group.id} model={group.model} />
    </section>
  );
}

/** How far off the forecasts of a series were on history, in its unit; R2 for those who read it. */
function Accuracy({ accuracy, unit }: { accuracy: ForecastSeriesItem['accuracy']; unit: string | null | undefined }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  if (accuracy?.rmse == null) return <span className={page.sub}>{t('forecasts.notTried')}</span>;
  return (
    <>
      <span className={css.r2}>{t('forecasts.rmse', { value: `${rough(shownValue(accuracy.rmse, unit), lang)} ${formatUnit(shownUnit(unit))}`.trim() })}</span>
      {accuracy.r2 != null && <span className={page.sub}>{`R² ${r2Text(accuracy.r2, lang, t)}`}</span>}
    </>
  );
}

/** Rows before one asks for all: a screen or two, the search finds the rest. */
const SHOWN = 30;
/** The curves of a group in the colour of its field, as everywhere. */
const TONE: Record<string, string> = { air: 'var(--field-air)' };

/** Where it goes from the value now: up, down, or neither when it moves by less than a fiftieth. */
function Way({ from, to }: { from: number; to: number }) {
  const { t } = useTranslation();
  const by = to - from;
  const way = Math.abs(by) <= 0.02 * Math.abs(from) ? 'steady' : by > 0 ? 'rising' : 'falling';
  return (
    <span className={css.way} data-way={{ steady: undefined, rising: 'up', falling: 'down' }[way]} role="img" aria-label={t(`forecasts.way.${way}`)} title={t(`forecasts.way.${way}`)}>
      {{ steady: '–', rising: '▲', falling: '▼' }[way]}
    </span>
  );
}

interface Rows {
  group: string;
  daily: boolean;
  municipality?: Within;
  /** Where a place lies, to be told after its name; what has none comes first. */
  beside?: (s: ForecastSeriesItem) => string | null;
  /** Said under the values of a series. */
  note?: (s: ForecastSeriesItem) => ReactNode;
  /** Which of the group's series to show; without it all. */
  only?: (s: ForecastSeriesItem) => boolean;
  /** What the list is called, where there is more than one on a page. */
  name?: string;
}

export function GroupSeries({ group, daily, municipality, beside, note, only, name }: Rows) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const series = useForecastSeries(group, municipality);
  const curves = useForecastCurves(group, municipality);
  const curveOf = useMemo(() => new Map(curves.data?.items.map((c) => [c.series_id, c])), [curves.data]);
  const quantities = useQuantities(lang);
  const [search, setSearch] = useState('');
  const [quantity, setQuantity] = useState('');
  const [all, setAll] = useState(false);
  const [order, setOrder] = useState<Order>('place');
  const nameOf = (code: string | null | undefined) =>
    code ? (quantities.data?.get(code)?.name ?? plainCode(code)) : '';
  return (
    <Answer query={series}>
      {(data) => {
        const items = only ? data.items.filter(only) : data.items;
        const codes = [...new Set(items.map((s) => s.quantity ?? ''))].filter(Boolean).sort();
        const found = items.filter(
          (s) =>
            (!quantity || s.quantity === quantity) &&
            `${s.place ?? ''} ${s.name ?? ''}`.toLocaleLowerCase(lang).includes(search.trim().toLocaleLowerCase(lang)),
        );
        const wells = items.filter(isDepth);
        const near = (s: ForecastSeriesItem) => beside?.(s) ?? '';
        const placed = beside ? [...found.filter((s) => !near(s)), ...found.filter(near).sort((a, b) => near(a).localeCompare(near(b), lang))] : found;
        const sorted = order === 'place' ? placed : inOrder(found, order);
        const rows = all ? sorted : sorted.slice(0, SHOWN);
        return (
          <>
          {wells.length > 0 && <Wells wells={wells} />}
          <section
            className={page.section}
            aria-label={name ?? t('forecasts.series')}
            style={{ '--tone': TONE[group] ?? 'var(--field-water)' } as CSSProperties}
          >
            {/* nothing to look for in a list of a few */}
            {(!only || items.length > 5) && <div className={css.filters}>
              <input
                type="search"
                value={search}
                placeholder={t('forecasts.search')}
                aria-label={t('forecasts.search')}
                onChange={(e) => setSearch(e.target.value)}
              />
              {codes.length > 1 && (
                <select
                  value={quantity}
                  aria-label={t('forecasts.quantity')}
                  onChange={(e) => setQuantity(e.target.value)}
                >
                  <option value="">{t('forecasts.allQuantities')}</option>
                  {codes.map((code) => (
                    <option key={code} value={code}>
                      {nameOf(code)}
                    </option>
                  ))}
                </select>
              )}
              {wells.length > 0 && (
                <select value={order} aria-label={t('wells.order')} onChange={(e) => setOrder(e.target.value as Order)}>
                  {(['place', 'rise', 'fall'] as const).map((o) => (
                    <option key={o} value={o}>
                      {t(`wells.orders.${o}`)}
                    </option>
                  ))}
                </select>
              )}
            </div>}
            {found.length === 0 ? (
              <NoData />
            ) : (
              <div className={page.scroll}>
                <table className={page.table}>
                  <thead>
                    <tr>
                      <th>{t('forecasts.place')}</th>
                      <th>{t('forecasts.curve')}</th>
                      <th>{t('forecasts.values')}</th>
                      <th>{t('forecasts.accuracy')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((s, i) => {
                      // the quantities of one place stand together under its name
                      const again = !!s.place && !isDepth(s) && rows[i - 1]?.place === s.place;
                      const end = endOf(curveOf.get(s.series_id));
                      const falls = s.measured != null && s.highest != null && end != null && s.highest <= s.measured;
                      const say = (v: number | null | undefined) =>
                        v == null ? '–' : formatValue(v, s.unit, lang, Math.abs(v) < 10 ? 2 : 1);
                      return (
                        <tr key={s.series_id} className={again ? css.again : undefined}>
                          <td>
                            {again ? (
                              <Link to={`/series/${s.series_id}`} className={css.quantity} aria-label={`${s.place}: ${seriesLabel(s, nameOf(s.quantity))}`}>
                                {seriesLabel(s, nameOf(s.quantity))}
                              </Link>
                            ) : (
                              <>
                                <Link to={`/series/${s.series_id}`}>{s.place ?? seriesLabel(s, nameOf(s.quantity))}</Link>
                                {near(s) && <small> · {near(s)}</small>}
                                {s.place && !isDepth(s) && <span className={page.sub}>{seriesLabel(s, nameOf(s.quantity))}</span>}
                              </>
                            )}
                          </td>
                          <td className={css.curveCell}>
                            {curveOf.has(s.series_id) && (
                              <SmallCurve
                                curve={curveOf.get(s.series_id)!}
                                label={t('forecasts.curveOf', {
                                  place: s.place ?? '',
                                  quantity: seriesLabel(s, nameOf(s.quantity)),
                                })}
                              />
                            )}
                          </td>
                          <td>
                            {isDepth(s) ? (
                              <DepthPairs well={s} />
                            ) : (
                            <dl className={css.pairs}>
                              <dt>{t('forecasts.now')}</dt>
                              <dd title={s.measured_at ? formatTime(s.measured_at, lang) : undefined}>
                                {say(s.measured)}
                              </dd>
                              {/* nothing higher ahead than now: say where it goes, not that the highest is in an hour */}
                              <dt>{t(falls ? 'forecasts.atEnd' : 'forecasts.highest')}</dt>
                              <dd>
                                {say(falls ? end : s.highest)}
                                {s.measured != null && s.highest != null && <Way from={s.measured} to={falls ? end : s.highest} />}
                                {!falls && s.highest_at && <small>{formatTime(s.highest_at, lang)}</small>}
                              </dd>
                            </dl>
                            )}
                            {note?.(s)}
                          </td>
                          <td>
                            <Accuracy accuracy={s.accuracy} unit={s.unit} />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {!all && found.length > SHOWN && (
              <button type="button" className={`${page.button} ${page.more}`} onClick={() => setAll(true)}>
                {t('forecasts.showAll', { n: formatNumber(found.length, lang) })}
              </button>
            )}
            <p className={css.reading}>{t(daily ? 'forecasts.accuracyNoteDaily' : 'forecasts.accuracyNote')}</p>
            <Attribution credits={data.attribution} />
          </section>
          </>
        );
      }}
    </Answer>
  );
}
