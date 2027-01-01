// The widgets of a dashboard: each takes its settings and the reader's filters and fetches what it
// shows by itself, with its own loading, empty and failed states.
import { lazy, Suspense, useLayoutEffect, useRef, type CSSProperties, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import {
  useAlerts,
  useEventSummary,
  useExpected,
  useQuantities,
  useLatestOf,
  useSeriesChart,
  type Alert,
  type DashboardWidget,
  type Series,
} from '../api/queries';
import { AlertList } from '../components/alerts/AlertList';
import { OfficialList } from '../components/alerts/OfficialWarnings';
import { Attribution } from '../components/Attribution';
import { EventPhases } from '../components/events/EventPhases';
import { useCalmTypes, useEventNames } from '../components/overview/eventNames';
import { diverging, sequential, WIND } from '../components/overview/geo';
import overview from '../components/overview/overview.module.css';
import { abroad, ownName, QuantityMap, useNewest } from '../components/overview/QuantityMap';
import { sampled } from '../components/remarks';
import { Curve, hasNoValue } from '../components/SeriesChart';
import curve from '../components/SeriesChart.module.css';
import { Answer, Failed, Forbidden, Loading, NoData } from '../components/states';
import { Value } from '../components/Value';
import { formatAge, formatDay, formatNumber, formatTime, formatUnit, formatValue, plainCode, seriesLabel, shownUnit, shownValues } from '../format';
import { eventColour, quantityColour } from '../colours';
import { Titled } from './Titled';
import { indicatorOf, ofSeries } from './about';
import css from './dashboard.module.css';
import { ExposureBuildings, ExposureMap, ExposureRanking, ExposureSummary } from './exposure';
import { IndicatorBody } from './IndicatorWidget';
import { Markdown } from './Markdown';
import { isComplete, PERIODS, type Filters, type Of } from './spec';
import { placeName } from '../placeName';

/** Drawings that only one dashboard has: loaded by who opens it. */
const Buoy = lazy(() => import('./buoy/Buoy'));
const Lake = lazy(() => import('./lake/Lake'));
const Basin = lazy(() => import('./basin/Basin'));
const Burja = lazy(() => import('./burja/Burja'));
const Sun = lazy(() => import('./sun/Sun'));
const Battery = lazy(() => import('./battery/Battery'));
const Charge = lazy(() => import('./charge/Charge'));
const Power = lazy(() => import('./power/Power'));
const Radiation = lazy(() => import('./radiation/Radiation'));
const Snow = lazy(() => import('./snow/Snow'));
const RiverBed = lazy(() => import('./bed/Bed'));
const Market = lazy(() => import('./market/Market'));
const RiverTown = lazy(() => import('./river/River'));
const Training = lazy(() => import('./training/Training'));
const Arrivals = lazy(() => import('./arrivals/Arrivals'));

/** `numbers`: the series of all the numbers on the dashboard, which are asked for together. */
export function Widget({ widget: w, filters, numbers }: {
  widget: DashboardWidget;
  filters: Filters;
  numbers: number[];
}) {
  const { t } = useTranslation();
  if (!isComplete(w))
    return (
      <Frame widget={w} title={t(`dashboard.types.${w.type}`)}>
        <p className={css.quiet}>{t('dashboard.unset')}</p>
      </Frame>
    );
  const chosen = (code: string) => (code === '$quantity' ? (filters.quantity ?? '') : code);
  switch (w.type) {
    case 'map':
      return <MapWidget widget={w} quantity={chosen(w.quantity)} />;
    case 'ranking':
      return <Ranking widget={w} quantity={chosen(w.quantity)} />;
    case 'timeseries':
      return <Timeseries widget={w} filters={filters} />;
    case 'stat':
      return w.count ? <Count widget={w} count={w.count} /> : <Newest widget={w} id={w.series!} numbers={numbers} />;
    case 'alert_list':
      return <Alerts widget={w} />;
    case 'indicator':
      return (
        <Frame widget={w} title={t(`indicator.title.${w.code}`, { defaultValue: w.code })}>
          <IndicatorBody widget={w} />
        </Frame>
      );
    case 'official_warnings':
      return (
        <Frame widget={w} title={t('official.title')}>
          <OfficialList />
        </Frame>
      );
    case 'table':
      return <Events widget={w} />;
    case 'bar':
      return <Bars widget={w} />;
    case 'heat_calendar':
      return <Calendar widget={w} />;
    case 'text':
      return <Text widget={w} />;
    case 'buoy': {
      const view = w.view ?? 'scene';
      return (
        <Frame widget={w} title={t(`buoy.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Buoy view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'lake': {
      const view = w.view ?? 'scene';
      return (
        <Frame widget={w} title={t(`lake.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Lake view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'basin': {
      const view = w.view ?? 'scene';
      return (
        <Frame widget={w} title={t(`basin.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Basin view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'burja': {
      const view = w.view ?? 'scene';
      return (
        <Frame widget={w} title={t(`burja.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Burja view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'sun_price': {
      const view = w.view ?? 'day';
      return (
        <Frame widget={w} title={t(`sunPrice.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Sun view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'battery': {
      const view = w.view ?? 'money';
      return (
        <Frame widget={w} title={t(`gridBattery.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Battery view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'network_charge': {
      const view = w.view ?? 'clock';
      return (
        <Frame widget={w} title={t(`networkCharge.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Charge view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'power_grid': {
      const view = w.view ?? 'day';
      return (
        <Frame widget={w} title={t(`power.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Power view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'radiation': {
      const view = w.view ?? 'rain';
      return (
        <Frame widget={w} title={t(`radiation.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Radiation view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'snow': {
      const view = w.view ?? 'scene';
      return (
        <Frame widget={w} title={t(`snow.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Snow view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'river_bed': {
      const view = w.view ?? 'scene';
      return (
        <Frame widget={w} title={t(`bed.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <RiverBed view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'property_market': {
      const view = w.view ?? 'map';
      return (
        <Frame widget={w} title={t(`market.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Market view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'river_town': {
      const view = w.view ?? 'scene';
      return (
        <Frame widget={w} title={t(`town.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <RiverTown view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'source_arrivals': {
      const view = w.view ?? 'timeline';
      return (
        <Frame widget={w} title={t(`arrivals.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Arrivals view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'training_data': {
      const view = w.view ?? 'proposal';
      return (
        <Frame widget={w} title={t(`training.view.${view}`)}>
          <Suspense fallback={<Loading />}>
            <Training view={view} />
          </Suspense>
        </Frame>
      );
    }
    case 'exposure_map':
    case 'exposure_summary':
    case 'exposure_ranking':
    case 'exposure_buildings': {
      const first = filters.hazard ?? 'flood';
      return (
        <Frame widget={w} title={t(`dashboard.types.${w.type}`)}>
          {w.type === 'exposure_map' ? (
            <ExposureMap first={first} />
          ) : w.type === 'exposure_summary' ? (
            <ExposureSummary first={first} />
          ) : w.type === 'exposure_ranking' ? (
            <ExposureRanking first={first} top={w.top ?? 15} />
          ) : (
            <ExposureBuildings first={first} top={w.top ?? 50} />
          )}
        </Frame>
      );
    }
  }
}

/** The title (its own, else what the widget calls itself) over the content. */
function Frame({
  widget: w,
  title,
  to,
  note,
  about,
  quantity,
  children,
}: {
  widget: DashboardWidget;
  title: string;
  /** The page with more of the same. */
  to?: string;
  note?: string;
  /** The indicator behind its "i", when the widget alone does not say which. */
  about?: string;
  /** What it shows, once that is known: the card takes the colour of its field. */
  quantity?: string | null;
  children: ReactNode;
}) {
  const { i18n } = useTranslation();
  const own = i18n.language === 'sl' ? w.title_sl || w.title_en : w.title_en || w.title_sl;
  const body = useRef<HTMLDivElement>(null);
  // before the effects of a chart inside, which reads the colour when it is made
  useLayoutEffect(() => {
    if (quantity) body.current?.closest('section')?.style.setProperty('--tone', quantityColour(quantity));
  }, [quantity]);
  return (
    <>
      {(own || title) && (
        <Titled code={about ?? indicatorOf(w)}>
          <h2 className={css.title}>{to ? <Link to={to}>{own || title}</Link> : own || title}</h2>
        </Titled>
      )}
      <div ref={body} className={css.body}>
        {children}
      </div>
      {note && <p className={css.note}>{note}</p>}
    </>
  );
}

function useQuantityName() {
  const { i18n } = useTranslation();
  const quantities = useQuantities(i18n.language);
  return (code: string | null | undefined) => (code ? (quantities.data?.get(code)?.name ?? plainCode(code)) : '');
}

/** A series by its place and quantity: "Litija: Discharge". */
function useSeriesTitle(series: Series | undefined) {
  const { t, i18n } = useTranslation();
  const nameOf = useQuantityName();
  const name = seriesLabel({ name: (i18n.language === 'sl' && series?.name_sl) || series?.name }, nameOf(series?.quantity ?? series?.variable));
  return [series?.place && placeName(series.place, t), name].filter(Boolean).join(': ');
}

function MapWidget({ widget, quantity }: { widget: Of<'map'>; quantity: string }) {
  const nameOf = useQuantityName();
  return (
    <Frame widget={widget} title={nameOf(quantity)} quantity={quantity}>
      <QuantityMap quantity={quantity} />
    </Frame>
  );
}

function Ranking({ widget: w, quantity }: { widget: Of<'ranking'>; quantity: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { latest, fresh: everywhere, name } = useNewest(quantity);
  const fresh = everywhere.filter((s) => !abroad(s)); // the coldest place of Slovenia is not a peak in Austria
  const order = w.order ?? 'highest';
  const all = fresh.map((s) => s.value);
  const low = Math.min(0, ...all);
  const reach = Math.max(...all) - low || 1;
  const rows = [...fresh]
    .sort((a, b) => (order === 'highest' ? b.value - a.value : a.value - b.value))
    .slice(0, w.top ?? 10);
  return (
    <Frame widget={w} title={t(`dashboard.rankingTitle.${order}`, { quantity: name })} quantity={quantity}>
      {latest.isPending ? (
        <Loading />
      ) : latest.isError ? (
        <Failed onRetry={() => void latest.refetch()} />
      ) : rows.length === 0 ? (
        <NoData />
      ) : (
        <>
          <ol className={css.rows} data-bars>
            {rows.map((r) => (
              <li key={r.series_id} style={{ '--share': `${(100 * (r.value - low)) / reach}%` } as CSSProperties}>
                <Link to={`/series/${r.series_id}`}>{[placeName(r.name, t), ownName(r, lang)].filter(Boolean).join(', ')}</Link>
                <span className={css.number}>
                  {formatValue(r.value, r.unit, lang, 1)}
                </span>
                <span className={css.age}>{formatAge(r.age_s, lang)}</span>
              </li>
            ))}
          </ol>
          <Attribution credits={latest.data.attribution} />
        </>
      )}
    </Frame>
  );
}

function Timeseries({ widget: w, filters }: { widget: Of<'timeseries'>; filters: Filters }) {
  const { i18n } = useTranslation();
  const chart = useSeriesChart(w.series, PERIODS[w.period ?? filters.period], i18n.language);
  const title = useSeriesTitle(chart.data?.series);
  return (
    <Frame
      widget={w}
      title={title}
      to={`/series/${w.series}`}
      about={ofSeries(chart.data?.series.key)}
      quantity={chart.data?.series.quantity}
    >
      <Answer query={chart} isEmpty={(c) => hasNoValue(c.data)}>
        {({ series, data, rules, forecast, weather_km }) => (
          <div className={curve.chart}>
            <Curve
              series={series}
              label={title}
              stored={data}
              start={data.start}
              end={data.end}
              rules={rules}
              run={forecast}
              weatherKm={weather_km}
              inDashboard
            />
          </div>
        )}
      </Answer>
    </Frame>
  );
}

function Newest({ widget, id, numbers }: { widget: Of<'stat'>; id: number; numbers: number[] }) {
  const { t } = useTranslation();
  const latest = useLatestOf(numbers);
  const data = latest.data?.items.find((s) => s.series_id === id);
  const title = useSeriesTitle(data);
  return (
    <Frame widget={widget} title={title} about={ofSeries(data?.key)} quantity={data?.quantity}>
      <Answer query={latest}>
        {(page) => !data ? (
          latest.isPlaceholderData ? <Loading /> : <Forbidden />
        ) : (
          <>
            <Link to={`/series/${id}`} className={css.stat}>
              <Value
                label={t('series.latest')}
                value={data.latest?.value}
                remark={data.latest?.remark}
                unit={formatUnit(data.unit)}
                time={data.latest?.ts}
                timeLabel={data.time_label}
                sample={sampled(data)}
                maxDigits={2}
              />
            </Link>
            <Attribution credits={page.attribution.filter((c) => c.source === data.source)} />
          </>
        )}
      </Answer>
    </Frame>
  );
}

function Count({ widget, count }: { widget: Of<'stat'>; count: 'open_alarms' | 'open_warnings' }) {
  const { t, i18n } = useTranslation();
  const alerts = useAlerts(['hazard'], i18n.language);
  const alarms = count === 'open_alarms';
  const title = t(`dashboard.counts.${count}`);
  return (
    <Frame widget={widget} title={title}>
      <Answer query={alerts}>
        {(page) => (
          <Link to={alarms ? '/alerts?level=alarm' : '/alerts'} className={css.stat}>
            <Value
              label={t('dashboard.now')}
              value={page.items.filter((a) => a.level === (alarms ? 'alarm' : 'warning')).length}
              time={alerts.dataUpdatedAt}
            />
          </Link>
        )}
      </Answer>
    </Frame>
  );
}

const RANK: Record<string, number> = { info: 0, warning: 1, alarm: 2 };
const rankOf = (level: string) => RANK[level] ?? 0;

function Alerts({ widget: w }: { widget: Of<'alert_list'> }) {
  const { t, i18n } = useTranslation();
  const alerts = useAlerts(['hazard'], i18n.language);
  const expected = useExpected(i18n.language);
  const asOf = alerts.dataUpdatedAt;
  return (
    <Frame
      widget={w}
      title={t('dashboard.warnings')}
      note={asOf > 0 ? t('dashboard.asOf', { time: formatTime(asOf, i18n.language) }) : undefined}
    >
      <Answer query={alerts}>
        {(page) => {
          const enough = (a: Alert) => rankOf(a.level) >= rankOf(w.min_level ?? 'warning');
          const open = page.items.filter(enough).sort((a, b) => rankOf(b.level) - rankOf(a.level));
          // what our forecasts expect comes after what is so now
          const items = [...open, ...(expected.data?.items ?? []).filter(enough)];
          if (items.length === 0) return <p className={css.quiet}>{t('alerts.none')}</p>;
          return (
            <>
              <AlertList items={items.slice(0, w.top ?? 10)} />
              <Attribution credits={[...page.attribution, ...(expected.data?.attribution ?? [])]} />
            </>
          );
        }}
      </Answer>
    </Frame>
  );
}

function Events({ widget: w }: { widget: Of<'table'> }) {
  const { t } = useTranslation();
  const types = useCalmTypes();
  const third = Math.max(2, Math.ceil((w.top ?? 10) / 3));
  return (
    <Frame widget={w} title={t('dashboard.types.table')}>
      {types !== null && <EventPhases rows={{ now: third + 1, coming: third, over: third }} filter={{ type: types }} />}
    </Frame>
  );
}

const LOCAL_DAY = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Ljubljana' }); // 2026-12-21

function Bars({ widget: w }: { widget: Of<'bar'> }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const days = w.days ?? 7;
  const byDay = w.by === 'day';
  const summary = useEventSummary(days);
  const { groupOf, nameOf } = useEventNames(lang);
  return (
    <Frame widget={w} title={t('dashboard.types.bar')} note={t('dashboard.barDays', { n: formatNumber(days, lang) })}>
      <Answer query={summary} isEmpty={(s) => s.by_hour.length === 0}>
        {(s) => {
          const by = new Map<string, number>();
          for (const h of s.by_hour) {
            const key = byDay ? LOCAL_DAY.format(new Date(h.hour)) : groupOf(h.type);
            by.set(key, (by.get(key) ?? 0) + h.n);
          }
          const rows = [...by.entries()].sort((a, b) => (byDay ? a[0].localeCompare(b[0]) : b[1] - a[1]));
          const most = Math.max(...rows.map(([, n]) => n));
          return (
            <>
              <ul className={`${overview.kinds} ${css.bars}`}>
                {rows.map(([key, n]) => (
                  <li key={key}>
                    <span className={overview.kindName}>{byDay ? formatDay(key, lang) : nameOf(key)}</span>
                    <span className={overview.kindBar}>
                      <span
                        style={{
                          width: `${(100 * n) / most}%`,
                          background: byDay ? 'var(--tone)' : eventColour(key),
                        }}
                      />
                    </span>
                    <span className={overview.kindCount}>{formatNumber(n, lang)}</span>
                  </li>
                ))}
              </ul>
              <Attribution credits={s.attribution} />
            </>
          );
        }}
      </Answer>
    </Frame>
  );
}

const DAY_MS = 86_400_000;
const dayNumber = (at: number) => Math.floor(at / DAY_MS) + 3; // days since a Monday: 1 January 1970 was a Thursday

function Calendar({ widget: w }: { widget: Of<'heat_calendar'> }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const chart = useSeriesChart(w.series, 365, lang, 400); // under 400 values: days
  const about = chart.data?.series;
  const title = useSeriesTitle(about);
  const last = about?.last_ts ? Math.floor(Date.parse(about.last_ts) / DAY_MS) * DAY_MS : 0;
  const start = last - 364 * DAY_MS;
  const say = (v: number) => formatValue(v, shownUnit(about?.unit), lang, 1); // the cells are in the unit that is shown
  return (
    <Frame widget={w} title={t('dashboard.calendarTitle', { name: title })} quantity={about?.quantity}>
      <Answer query={chart} isEmpty={(c) => hasNoValue(c.data)}>
        {({ series, data: d }) => {
          const shown = shownValues(d.value, series.unit);
          const cells = d.ts.flatMap((ts, i) => {
            const v = shown[i];
            return v == null || Date.parse(ts) < start ? [] : [{ day: dayNumber(Date.parse(ts)), at: ts, v }];
          });
          const values = cells.map((c) => c.v);
          const classes = /^(air|water)_temperature$/.test(series.quantity ?? '')
            ? diverging(values)
            : sequential(values, series.quantity?.startsWith('wind_') ? WIND : undefined);
          const firstWeek = Math.floor(dayNumber(start) / 7);
          const text = t('dashboard.calendarText', {
            min: say(Math.min(...values)),
            max: say(Math.max(...values)),
            n: formatNumber(new Set(cells.map((c) => c.day)).size, lang),
          });
          return (
            <>
              {/* a column is a week, a row a day of the week, Monday on top */}
              <svg viewBox="0 0 689 91" className={css.calendar} role="img" aria-label={text}>
                {cells.map((c) => (
                  <rect
                    key={c.at}
                    x={(Math.floor(c.day / 7) - firstWeek) * 13}
                    y={(c.day % 7) * 13}
                    width="11.5"
                    height="11.5"
                    rx="2"
                    fill={classes.colours[classes.classOf(c.v)]}
                  >
                    <title>{t('dashboard.calendarCell', { day: formatDay(c.at, lang), value: say(c.v) })}</title>
                  </rect>
                ))}
              </svg>
              <p className={css.note}>{text}</p>
              <Attribution credits={d.attribution} />
            </>
          );
        }}
      </Answer>
    </Frame>
  );
}

function Text({ widget: w }: { widget: Of<'text'> }) {
  const { i18n } = useTranslation();
  const text = (i18n.language === 'sl' ? w.md_sl || w.md_en : w.md_en || w.md_sl) ?? '';
  const words = (
    <div className={css.words}>
      <Markdown text={text} />
    </div>
  );
  return w.title_en || w.title_sl ? (
    <Frame widget={w} title="">
      {words}
    </Frame>
  ) : (
    <div className={css.body}>{words}</div>
  );
}
