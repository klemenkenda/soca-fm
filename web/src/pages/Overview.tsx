// The first page: what the twin knows now. A row of counts, a map with one layer at a time (stations
// by their newest value, or where events happened), the last day's events, and a week of events by
// hour. Each layer names its source; every colour has a legend and a hover that says the number.
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router';

import {
  useAlerts,
  useEventSummary,
  useMapBase,
  useQuantities,
  useRecentEvents,
  useSources,
  type EventItem,
} from '../api/queries';
import { AlertList } from '../components/alerts/AlertList';
import { OfficialWarnings } from '../components/alerts/OfficialWarnings';
import { Expected } from '../components/alerts/Expected';
import { Attribution } from '../components/Attribution';
import { Activity } from '../components/overview/Activity';
import { useEventNames } from '../components/overview/eventNames';
import { HEAT, HEAT_EDGES, heatClass } from '../components/overview/geo';
import css from '../components/overview/overview.module.css';
import { QuantityMap } from '../components/overview/QuantityMap';
import { SloveniaMap, type Cell } from '../components/overview/SloveniaMap';
import { formatAge, formatNumber, formatTime } from '../format';
import { StoreStrip } from './Situation';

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
function useWidth() {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(900);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const seen = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width));
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  return [box, width] as const;
}

export function Overview() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [params, setParams] = useSearchParams();
  const layer = LAYERS.includes(params.get('layer') ?? '') ? params.get('layer')! : LAYERS[0]!;
  const isEvents = layer === 'events';

  const sources = useSources(lang);
  const quantities = useQuantities(lang);
  const base = useMapBase();
  const day = useEventSummary(1);
  const week = useEventSummary(7);
  const [since] = useState(() => new Date(Math.floor(Date.now() / 3_600_000) * 3_600_000 - 86_400_000).toISOString());
  const recent = useRecentEvents(since);
  const [activityBox, activityWidth] = useWidth();

  const { groupOf, nameOf } = useEventNames(lang);
  const quantityName = (code: string) =>
    code === 'events' ? t('overview.eventsLayer') : (quantities.data?.get(code)?.name ?? code.replace(/_/g, ' '));

  // the event grid of the last day
  const cells: Cell[] = useMemo(() => {
    if (!day.data) return [];
    const by = new Map<string, { lon: number; lat: number; n: number; types: Map<string, number> }>();
    for (const c of day.data.cells) {
      const k = `${c.lon},${c.lat}`;
      const cell = by.get(k) ?? { lon: c.lon, lat: c.lat, n: 0, types: new Map<string, number>() };
      cell.n += c.n;
      const g = groupOf(c.type);
      cell.types.set(g, (cell.types.get(g) ?? 0) + c.n);
      by.set(k, cell);
    }
    return [...by.values()].map((c) => ({
      lon: c.lon,
      lat: c.lat,
      colour: HEAT[heatClass(c.n)]!,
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
  }, [day.data, groupOf, nameOf, t, lang]);

  // the last day by kind
  const dayGroups = useMemo(() => {
    const by = new Map<string, number>();
    for (const r of day.data?.by_hour ?? []) by.set(groupOf(r.type), (by.get(groupOf(r.type)) ?? 0) + r.n);
    return [...by.entries()].sort((a, b) => b[1] - a[1]);
  }, [day.data, groupOf]);
  const dayMax = Math.max(1, ...dayGroups.map(([, n]) => n));
  // lightning comes in hundreds; the list shows the rest
  const notable = (recent.data?.items ?? []).filter((e: EventItem) => groupOf(e.type) !== 'lightning').slice(0, 7);

  return (
    <>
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
                cellDeg={day.data?.cell_deg}
                label={t('overview.mapLabel', { layer: quantityName(layer) })}
              />
              <div className={css.mapFoot}>
                <ol className={css.legend} aria-label={t('overview.legend')}>
                  {HEAT.map((colour, i) => (
                    <li key={i}>
                      <span className={css.swatch} style={{ background: colour }} aria-hidden="true" />
                      {i === 0
                        ? '1'
                        : i === HEAT.length - 1
                          ? t('overview.from', { v: HEAT_EDGES[i - 1] })
                          : `${HEAT_EDGES[i - 1]}–${HEAT_EDGES[i]! - 1}`}
                    </li>
                  ))}
                  <li className={css.legendUnit}>{t('overview.perCell')}</li>
                </ol>
                <span className={css.count}>{t('overview.eventsDay')}</span>
              </div>
            </>
          ) : (
            <QuantityMap quantity={layer} />
          )}
        </section>

        <div className={css.stack}>
          <AlertsCard />
          <section className={css.card} aria-labelledby="day-title">
            <div className={css.cardHead}>
              <h2 id="day-title">{t('overview.lastDay')}</h2>
            </div>
            {dayGroups.length === 0 ? (
              <p className={css.quiet}>{day.isPending ? t('state.loading') : t('overview.noEvents')}</p>
            ) : (
              <ul className={css.kinds}>
                {dayGroups.map(([g, n]) => (
                  <li key={g}>
                    <span className={css.kindName}>{nameOf(g)}</span>
                    <span className={css.kindBar}>
                      <span style={{ width: `${(100 * n) / dayMax}%` }} />
                    </span>
                    <span className={css.kindCount}>{formatNumber(n, lang)}</span>
                  </li>
                ))}
              </ul>
            )}
            <h3 className={css.subhead}>{t('overview.recent')}</h3>
            {notable.length === 0 ? (
              <p className={css.quiet}>{recent.isPending ? t('state.loading') : t('overview.noEvents')}</p>
            ) : (
              <ul className={css.events}>
                {notable.map((e) => (
                  <li key={e.event_id}>
                    <span className={css.eventName}>{nameOf(e.type)}</span>
                    <span className={css.eventWhen}>
                      {formatAge((recent.dataUpdatedAt - new Date(e.t_start).getTime()) / 1000, lang)}
                    </span>
                    {e.severity != null && e.severity >= 3 && (
                      <span className={css.severity} data-level={e.severity}>
                        {t('overview.severity', { n: e.severity })}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

      <section className={css.card} aria-labelledby="week-title">
        <div className={css.cardHead}>
          <h2 id="week-title">{t('overview.activity')}</h2>
          <ol className={css.legend} aria-label={t('overview.legend')}>
            {HEAT.map((colour, i) => (
              <li key={i}>
                <span className={css.swatch} style={{ background: colour }} aria-hidden="true" />
                {i === 0
                  ? '1'
                  : i === HEAT.length - 1
                    ? t('overview.from', { v: HEAT_EDGES[i - 1] })
                    : `${HEAT_EDGES[i - 1]}–${HEAT_EDGES[i]! - 1}`}
              </li>
            ))}
            <li className={css.legendUnit}>{t('overview.perHour')}</li>
          </ol>
        </div>
        <div ref={activityBox}>
          {week.data ? (
            <Activity summary={week.data} groupOf={groupOf} nameOf={nameOf} width={activityWidth} />
          ) : (
            <p className={css.quiet}>{t('state.loading')}</p>
          )}
        </div>
        <Attribution credits={week.data?.attribution} />
      </section>
      <p className={css.quiet}>
        <Link to="/licences">{t('licences.title')}</Link>
      </p>
    </>
  );
}

/** The open warnings of hazards, alarms first: what is happening now, each a link to its place on the map. */
function AlertsCard() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const alerts = useAlerts(['hazard'], lang);
  const items = alerts.data?.items ?? [];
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
                  alarms: formatNumber(alarms, lang),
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
          <AlertList items={items.slice(0, 6)} />
          {items.length > 6 && (
            <p className={css.more}>
              <Link to="/map">{t('alerts.all', { n: formatNumber(items.length, lang) })}</Link>
            </p>
          )}
        </>
      )}
      <Expected most={5} />
    </section>
  );
}
