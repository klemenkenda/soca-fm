// The first page: what the twin knows now. A row of counts, a map with one layer at a time (stations
// by their newest value, or where events happened), the last day's events, and a week of events by
// hour. Each layer names its source; every colour has a legend and a hover that says the number.
import { lazy, Suspense, useMemo, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link } from '../components/Link';
import {
  useAlerts,
  useDashboards,
  useEventsBetween,
  useEventSummary,
  useMapBase,
  useQuantities,
  useSources,
} from '../api/queries';
import { AlertList } from '../components/alerts/AlertList';
import { detailOf, glyphOf, titleOfAlert } from '../components/alerts/kinds';
import { OfficialWarnings } from '../components/alerts/OfficialWarnings';
import { Expected } from '../components/alerts/Expected';
import { Attribution, CreditsBelow } from '../components/Attribution';
import { Activity } from '../components/overview/Activity';
import { useNothing } from '../components/events/Access';
import { EventPhases } from '../components/events/EventPhases';
import { useEventNames } from '../components/overview/eventNames';
import { heatClass } from '../components/overview/geo';
import { QuakeLegend } from '../components/overview/QuakeLegend';
import css from '../components/overview/overview.module.css';
import { QuantityMap } from '../components/overview/QuantityMap';
import { SloveniaMap, type Cell, type Station } from '../components/overview/SloveniaMap';
import { ROAD_GLYPHS } from '../components/roadWeather/glyphs';
import { useRoadWeather } from '../components/roadWeather/useRoadWeather';
import { StoreStrip } from '../components/overview/StoreStrip';
import { eventColour, quakeColour, shade } from '../colours';
import { formatNumber, formatTime } from '../format';
import { useNarrow, useNow, useWidth } from '../hooks';
import { groupOfImportant, IMPORTANT, inWeek, isImportant, LEAST } from '../important';
import { Foot } from '../shell/Foot';

const Bands = lazy(() => import('../components/board/bands/Bands').then((m) => ({ default: m.Bands })));

/** The layers of the map: quantities measured at stations, and where events happened. */
const LAYERS = [
  'air_temperature',
  'precipitation',
  'wind_speed',
  'snow_depth',
  'discharge',
  'water_temperature',
  'events',
];

const HOUR = 3_600_000;
/** What is only important from a severity on; the week's counts do not tell it, so these come one by one. */
const GRADED = [...new Set(Object.values(LEAST))].map((least) => ({ types: Object.keys(LEAST).filter((type) => LEAST[type] === least), least: least || undefined }));
const SQUARE = 0.05; // degrees: a cell of the map
/** So many kinds have a bar; the rest are one line of words. */
const BARS = 6;

export function Overview() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [params, setParams] = useSearchParams();
  const layer = LAYERS.includes(params.get('layer') ?? '') ? params.get('layer')! : LAYERS[0]!;
  const isEvents = layer === 'events';

  const sources = useSources(lang);
  const quantities = useQuantities(lang);
  const base = useMapBase();
  const now = useNow();
  const hour = Math.floor(now / HOUR) * HOUR;
  const [since, until] = [new Date(hour - 24 * HOUR).toISOString(), new Date(hour + HOUR).toISOString()];
  const day = useEventsBetween([{ types: IMPORTANT }], since, until);
  const events = useMemo(() => day.items.filter((e) => isImportant(e) && Date.parse(e.t_start) <= now), [day.items, now]);
  const week = useEventSummary(7);
  const dashboards = useDashboards(lang); // the full list is not open to everybody
  const graded = useEventsBetween(GRADED, week.data?.start, until);
  const [activityBox, activityWidth] = useWidth();
  const narrow = useNarrow();

  const { nameOf } = useEventNames(lang);
  const nothing = useNothing();
  const quantityName = (code: string) =>
    code === 'events' ? t('overview.eventsLayer') : (quantities.data?.get(code)?.name ?? t(`overview.layerName.${code}`)); // the code is English, and never shown

  // the event grid of the last day
  const cells: Cell[] = useMemo(() => {
    const by = new Map<string, { lon: number; lat: number; n: number; types: Map<string, number> }>();
    for (const e of events) {
      if (e.type === 'earthquake' || e.type === 'weather_condition' || e.lon == null || e.lat == null) continue; // these have marks of their own
      const [lon, lat] = [Math.floor(e.lon / SQUARE) * SQUARE, Math.floor(e.lat / SQUARE) * SQUARE];
      const k = `${lon.toFixed(2)},${lat.toFixed(2)}`;
      const cell = by.get(k) ?? { lon, lat, n: 0, types: new Map<string, number>() };
      cell.n += 1;
      const g = groupOfImportant(e.type)!;
      cell.types.set(g, (cell.types.get(g) ?? 0) + 1);
      by.set(k, cell);
    }
    return [...by.values()].map((c) => ({
      lon: c.lon,
      lat: c.lat,
      // the commonest kind of the square gives the hue, the number the strength
      colour: shade(eventColour([...c.types].sort((a, b) => b[1] - a[1])[0]![0]), 1 + heatClass(c.n)),
      tip: (
        <>
          <b>{t('overview.eventCount', { count: c.n, n: formatNumber(c.n, lang) })}</b>
          {[...c.types.entries()]
            .sort((a, b) => b[1] - a[1])
            .slice(0, 4)
            .map(([g, n]) => (
              <span key={g}>
                {nameOf(g)}: {formatNumber(n, lang)}
              </span>
            ))}
        </>
      ),
    }));
  }, [events, nameOf, t, lang]);

  const shocks: Station[] = events.flatMap((e) =>
    e.type !== 'earthquake' || e.lon == null || e.lat == null
      ? []
      : {
          key: e.event_id,
          lon: e.lon,
          lat: e.lat,
          colour: quakeColour(e.magnitude),
          r: 6 + 3.5 * Math.max(0, e.magnitude ?? 0),
          tip: (
            <>
              <b>
                {nameOf('earthquake')}, {t('overview.magnitude')} {formatNumber(e.magnitude ?? 0, lang, 1)}
              </b>
              <span>{formatTime(e.t_start, lang)}</span>
            </>
          ),
        },
  );

  // dangerous weather on the roads: what lasts now, also when it began before the last day
  const road = useRoadWeather(isEvents);
  const signs: Station[] = road.points.map((p) => ({ key: p.id, lon: p.lon, lat: p.lat, colour: eventColour('weather_condition'), glyph: ROAD_GLYPHS[p.kind], tip: <span>{p.line}</span> }));

  // measured gusts above their limit: on every layer, for they are what goes on now
  const open = useAlerts(['hazard'], lang);
  // an alarm is drawn last, so it lies above a warning beside it
  const gusts: Station[] = [...(open.data?.items ?? [])].sort((a, b) => Number(a.level === 'alarm') - Number(b.level === 'alarm')).flatMap((a) =>
    glyphOf(a) !== 'wind' || a.lon == null || a.lat == null
      ? []
      : {
          key: -a.alert_id, // the other marks have ids of series and events
          lon: a.lon,
          lat: a.lat,
          colour: '',
          alert: { glyph: 'wind' as const, level: a.level },
          href: `/situation?alert=${a.alert_id}`,
          tip: (
            <>
              <b>{titleOfAlert(a, t)}</b>
              <span>
                {t(`chart.level.${a.level}`)}, {detailOf(a, t, lang, now)}
              </span>
            </>
          ),
        },
  );

  // the last day by kind
  const dayGroups = useMemo(() => {
    const by = new Map<string, number>();
    for (const e of events) by.set(groupOfImportant(e.type)!, (by.get(groupOfImportant(e.type)!) ?? 0) + 1);
    return [...by.entries()].sort((a, b) => b[1] - a[1]);
  }, [events]);
  const dayMax = Math.max(1, ...dayGroups.map(([, n]) => n));

  // the week by hour: as the store counts them, but those that are important only from a severity on one by one
  const weekly = useMemo(() => {
    if (!week.data) return undefined;
    const counted = week.data.by_hour.filter((r) => {
      const g = groupOfImportant(r.type);
      return g && !(g in LEAST);
    });
    const single = inWeek(graded.items).filter((e) => groupOfImportant(e.type)! in LEAST && Date.parse(e.t_start) <= now).map((e) => ({
      type: e.type,
      hour: new Date(Math.floor(Date.parse(e.t_start) / HOUR) * HOUR).toISOString(),
      n: 1,
      magnitude: e.magnitude ?? null,
    }));
    return { ...week.data, by_hour: [...counted, ...single] };
  }, [week.data, graded.items, now]);

  return (
    <CreditsBelow>
      <header className={css.head}>
        <h1>{t('overview.title')}</h1>
        {sources.dataUpdatedAt > 0 && <p className={css.sub}>{formatTime(sources.dataUpdatedAt, lang)}</p>}
      </header>

      <StoreStrip />

      <div className={css.grid}>
        <section className={css.card} aria-labelledby="map-title">
          <div className={css.cardHead}>
            <h2 id="map-title">{t('overview.map')}</h2>
            <div className={css.layers} role="group" aria-label={t('overview.layers')}>
              {LAYERS.map((code) => (
                <button
                  key={code}
                  type="button"
                  aria-pressed={code === layer}
                  onClick={() => setParams(code === LAYERS[0] ? {} : { layer: code }, { replace: true })}
                >
                  {quantityName(code)}
                </button>
              ))}
            </div>
          </div>
          {isEvents ? (
            <>
              <SloveniaMap
                base={base.data}
                cells={cells}
                stations={[...shocks, ...signs, ...gusts]}
                cellDeg={SQUARE}
                label={t('overview.mapLabel', { layer: quantityName(layer) })}
              />
              <div className={css.mapFoot}>
                <div className={css.legendRow}>
                  <ol className={css.legend} aria-label={t('overview.legend')}>
                    {dayGroups
                      .filter(([g]) => g !== 'earthquake')
                      .map(([g]) => (
                        <li key={g}>
                          <span className={css.swatch} style={{ background: eventColour(g) }} aria-hidden="true" />
                          {nameOf(g)}
                        </li>
                      ))}
                    <li className={css.legendUnit}>{t('overview.cellHint')}</li>
                  </ol>
                  {shocks.length > 0 && <QuakeLegend />}
                </div>
                <span className={css.count}>{t('overview.eventsDay')}</span>
              </div>
            </>
          ) : (
            <QuantityMap quantity={layer} above={gusts} />
          )}
        </section>

        <div className={css.beside}>
        <div className={css.stack}>
          <AlertsCard />
          <section className={css.card} aria-labelledby="day-title">
            <div className={css.cardHead}>
              <h2 id="day-title">{t('overview.lastDay')}</h2>
            </div>
            {dayGroups.length === 0 ? (
              <p className={css.quiet}>{day.isPending ? t('state.loading') : day.isError ? t('state.failed') : nothing('important', t('overview.noEvents'))}</p>
            ) : (
              <ul className={css.kinds}>
                {dayGroups.slice(0, BARS).map(([g, n]) => (
                  <li key={g} style={{ '--tone': eventColour(g) } as CSSProperties}>
                    <span className={css.kindName}>
                      <span className={css.dot} aria-hidden="true" />
                      {nameOf(g)}
                    </span>
                    <span className={css.kindBar}>
                      <span style={{ width: `${(100 * n) / dayMax}%` }} />
                    </span>
                    <span className={css.kindCount}>{formatNumber(n, lang)}</span>
                  </li>
                ))}
              </ul>
            )}
            {day.more && <p className={css.others}>{t('overview.onlyNewest', { n: formatNumber(day.items.length, lang) })}</p>}
            {dayGroups.length > BARS && (
              <p className={css.others}>
                {dayGroups.slice(BARS).map(([g, n]) => `${nameOf(g)} ${formatNumber(n, lang)}`).join(' · ')}
              </p>
            )}
            <h3 className={css.subhead}>{t('overview.recent')}</h3>
            <EventPhases brief rows={{ now: 3, coming: 2, over: 1 }} filter={{ type: IMPORTANT, start: since }} />
            {dashboards.data?.items.some((d) => d.slug === 'events') && (
              <p className={css.more}>
                <Link to="/dashboards/events">{t('overview.allEvents')}</Link>
              </p>
            )}
          </section>
        </div>
        </div>
      </div>

      <section className={css.card} aria-labelledby="week-title">
        <div className={css.cardHead}>
          <h2 id="week-title">{t('overview.activity')}</h2>
          <div className={css.legendRow}>
            <span className={css.count}>{t('overview.fewMany')}</span>
            {weekly?.by_hour.some((h) => h.type === 'earthquake') && <QuakeLegend />}
          </div>
        </div>
        <div ref={activityBox}>
          {weekly ? (
            <Activity summary={weekly} groupOf={(type) => groupOfImportant(type) ?? type} nameOf={nameOf} width={activityWidth} />
          ) : (
            <p className={css.quiet}>{t(week.isError ? 'state.failed' : 'state.loading')}</p>
          )}
        </div>
        <Attribution credits={week.data?.attribution} />
      </section>
      <p className={css.links}>
        <Link to="/licences">{t('licences.title')}</Link>
      </p>
      <Foot>
        <Suspense>
          <Bands one={narrow} />
        </Suspense>
      </Foot>
    </CreditsBelow>
  );
}

/** The open warnings of hazards, alarms first: what is happening now, each a link to its place on the map. */
function AlertsCard() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const alerts = useAlerts(['hazard'], lang);
  // only the first few are shown: an alarm must be among them
  const items = [...(alerts.data?.items ?? [])].sort((a, b) => Number(b.level === 'alarm') - Number(a.level === 'alarm'));
  const alarms = items.filter((a) => a.level === 'alarm').length;
  return (
    <section className={css.card} aria-labelledby="alerts-title">
      <div className={css.cardHead}>
        <h2 id="alerts-title">{t('alerts.title')}</h2>
        {items.length > 0 && (
          <span className={css.count}>
            {alarms > 0
              ? t('alerts.countAlarms', {
                  count: items.length,
                  n: formatNumber(items.length, lang),
                  alarms: t('alerts.alarms', { count: alarms, n: formatNumber(alarms, lang) }),
                })
              : t('alerts.count', { count: items.length, n: formatNumber(items.length, lang) })}
          </span>
        )}
      </div>
      <OfficialWarnings />
      {alerts.isPending ? (
        <p className={css.quiet}>{t('state.loading')}</p>
      ) : alerts.isError ? (
        <p className={css.quiet}>{t('state.failed')}</p>
      ) : items.length === 0 ? (
        <p className={css.quiet}>{t('alerts.none')}</p>
      ) : (
        <>
          <AlertList items={items.slice(0, 4)} />
          {items.length > 4 && (
            <p className={css.more}>
              <Link to="/map">{t('alerts.all', { n: formatNumber(items.length, lang) })}</Link>
            </p>
          )}
        </>
      )}
      <Expected most={2} />
    </section>
  );
}
