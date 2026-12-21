// The first page: what the twin knows now. A row of counts, a map with one layer at a time (stations
// by their newest value, or where events happened), the last day's events, and a week of events by
// hour. Each layer names its source; every colour has a legend and a hover that says the number.
import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router';

import {
  useAlerts,
  useEventSummary,
  useEventTypes,
  useLatest,
  useMapBase,
  useQuantities,
  useRecentEvents,
  useSources,
  type EventItem,
  type LatestItem,
} from '../api/queries';
import { Attribution } from '../components/Attribution';
import { Activity } from '../components/overview/Activity';
import {
  barTop,
  diverging,
  even,
  HEAT,
  HEAT_EDGES,
  heatClass,
  plausible,
  sequential,
  type Classes,
} from '../components/overview/geo';
import css from '../components/overview/overview.module.css';
import { BAR_MAX, SloveniaMap, type Cell, type Station } from '../components/overview/SloveniaMap';
import { formatAge, formatNumber, formatTime, formatUnit } from '../format';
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
/** How each layer's values are shown: cold and warm around 0 °C, even steps, quantiles, or bars of the amount. */
const DIVERGING = new Set(['air_temperature']);
const EVEN = new Set(['water_temperature']);
/** Values that gather around a typical one, so a value far from it is a broken sensor. */
const NEAR = new Set(['air_temperature', 'water_temperature']);
const BARS: Record<string, string> = { snow_depth: 'var(--seq-3)', precipitation: 'var(--seq-5)' };
/** A station's value older than this is not on the map: it would not be "now". */
const FRESH_S = 26 * 3600;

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

function Legend({ classes, unit, digits }: { classes: Classes; unit: string; digits: number }) {
  const { t, i18n } = useTranslation();
  const n = (v: number) => formatNumber(v, i18n.language, digits);
  const e = classes.edges;
  return (
    <ol className={css.legend} aria-label={t('overview.legend')}>
      {classes.colours.map((colour, i) => (
        <li key={i}>
          <span className={css.swatch} style={{ background: colour }} aria-hidden="true" />
          {e.length === 0
            ? t('overview.all')
            : i === 0
              ? t('overview.below', { v: n(e[0]!) })
              : i === e.length
                ? t('overview.from', { v: n(e[i - 1]!) })
                : `${n(e[i - 1]!)} – ${n(e[i]!)}`}
        </li>
      ))}
      {unit && <li className={css.legendUnit}>{unit}</li>}
    </ol>
  );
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
  const latest = useLatest(isEvents ? undefined : layer);
  const day = useEventSummary(1);
  const week = useEventSummary(7);
  const types = useEventTypes(lang);
  const [since] = useState(() => new Date(Math.floor(Date.now() / 3_600_000) * 3_600_000 - 86_400_000).toISOString());
  const recent = useRecentEvents(since);
  const [activityBox, activityWidth] = useWidth();

  const groupOf = useCallback(
    (code: string) => {
      let at = code;
      for (let i = 0; i < 4; i++) {
        const parent = types.data?.get(at)?.parent;
        if (!parent) break;
        at = parent;
      }
      return at;
    },
    [types.data],
  );
  const nameOf = useCallback(
    (code: string) => types.data?.get(code)?.name ?? t(`eventType.${code}`, { defaultValue: code.replace(/_/g, ' ') }),
    [types.data, t],
  );
  const quantityName = (code: string) =>
    code === 'events' ? t('overview.eventsLayer') : (quantities.data?.get(code)?.name ?? code.replace(/_/g, ' '));

  // the stations of the layer, coloured by class
  const recentOnes = useMemo(
    () =>
      (latest.data?.items ?? []).filter(
        (s): s is LatestItem & { lon: number; lat: number; value: number } =>
          s.lon != null && s.lat != null && s.value != null && s.age_s <= FRESH_S,
      ),
    [latest.data],
  );
  // a broken sensor (a citizen thermometer at -110 °C) is left off the map and counted, so the scale shows the weather
  const quantity = quantities.data?.get(layer);
  const [fresh, implausible] = useMemo(() => {
    const ok = plausible(
      recentOnes.map((s) => s.value),
      quantity?.valid_min,
      quantity?.valid_max,
      NEAR.has(layer),
    );
    return [recentOnes.filter((s) => ok(s.value)), recentOnes.filter((s) => !ok(s.value))];
  }, [recentOnes, quantity, layer]);
  const classes = useMemo(() => {
    const values = fresh.map((s) => s.value);
    return DIVERGING.has(layer) ? diverging(values) : EVEN.has(layer) ? even(values) : sequential(values);
  }, [fresh, layer]);
  const unit = formatUnit(fresh[0]?.unit);
  const digits = layer === 'discharge' ? 1 : 1;
  // snow and rain are amounts: a bar per station, as tall as the amount on one scale for all
  const barColour = BARS[layer];
  const top = barColour ? barTop(fresh.map((s) => s.value)) : 1;
  const stations: Station[] = fresh.map((s) => ({
    key: s.series_id,
    lon: s.lon,
    lat: s.lat,
    colour: barColour ?? classes.colours[classes.classOf(s.value)]!,
    bar: barColour ? s.value / top : undefined,
    href: `/series/${s.series_id}`,
    tip: (
      <>
        <b>{s.name}</b>
        <span>
          {formatNumber(s.value, lang, digits)} {unit}
        </span>
        <span className={css.tipDim}>{formatAge(s.age_s, lang)}</span>
      </>
    ),
  }));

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
          <SloveniaMap
            base={base.data}
            stations={isEvents ? [] : stations}
            cells={isEvents ? cells : []}
            cellDeg={day.data?.cell_deg}
            label={t('overview.mapLabel', { layer: quantityName(layer) })}
          />
          <div className={css.mapFoot}>
            {isEvents ? (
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
            ) : (
              fresh.length > 0 &&
              (barColour ? (
                <ol className={css.barLegend} aria-label={t('overview.legend')}>
                  {[top / 4, top / 2, top].map((v) => (
                    <li key={v}>
                      <span
                        style={{ height: 3 + (BAR_MAX * (v / top)) / 3, background: barColour }}
                        aria-hidden="true"
                      />
                      {formatNumber(v, lang, 1)} {unit}
                    </li>
                  ))}
                  <li className={css.legendUnit}>{t('overview.barHint')}</li>
                </ol>
              ) : (
                <Legend classes={classes} unit={unit} digits={digits} />
              ))
            )}
            <span className={css.count}>
              {isEvents
                ? t('overview.eventsDay')
                : latest.isPending
                  ? t('state.loading')
                  : t('overview.stations', { count: fresh.length, n: formatNumber(fresh.length, lang) })}
              {!isEvents && implausible.length > 0 && (
                <>
                  {', '}
                  <span
                    title={implausible
                      .map((s) => `${s.name}: ${formatNumber(s.value, lang, digits)} ${unit}`)
                      .join('\n')}
                  >
                    {t('overview.implausible', {
                      count: implausible.length,
                      n: formatNumber(implausible.length, lang),
                    })}
                  </span>
                </>
              )}
            </span>
          </div>
          {!isEvents && fresh.length > 0 && (
            <details className={css.table}>
              <summary>{t('overview.asTable')}</summary>
              <table>
                <thead>
                  <tr>
                    <th>{t('overview.station')}</th>
                    <th className={css.num}>{quantityName(layer)}</th>
                    <th>{t('overview.measured')}</th>
                  </tr>
                </thead>
                <tbody>
                  {[...fresh]
                    .sort((a, b) => b.value - a.value)
                    .map((s) => (
                      <tr key={s.series_id}>
                        <td>
                          <Link to={`/series/${s.series_id}`}>{s.name}</Link>
                        </td>
                        <td className={css.num}>
                          {formatNumber(s.value, lang, digits)} {unit}
                        </td>
                        <td>{formatAge(s.age_s, lang)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </details>
          )}
          {!isEvents && <Attribution credits={latest.data?.attribution} />}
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
      {alerts.isPending ? (
        <p className={css.quiet}>{t('state.loading')}</p>
      ) : alerts.isError ? (
        <p className={css.quiet}>{t('state.failed')}</p>
      ) : items.length === 0 ? (
        <p className={css.quiet}>{t('alerts.none')}</p>
      ) : (
        <>
          <ul className={css.alerts}>
            {items.slice(0, 6).map((a) => (
              <li key={a.alert_id}>
                <span className={css.tri} data-level={a.level} aria-hidden="true" />
                <span className={css.alertText}>
                  {a.entity_id != null ? <Link to={`/map?place=${a.entity_id}`}>{a.title}</Link> : a.title}
                  <small>
                    {t(`chart.level.${a.level}`)}
                    {a.last_value != null &&
                      `, ${t('alerts.value', {
                        value: formatNumber(a.last_value, lang, 3),
                        threshold: formatNumber(a.threshold ?? NaN, lang, 3),
                        unit: formatUnit(a.unit),
                      })}`}
                  </small>
                </span>
              </li>
            ))}
          </ul>
          {items.length > 6 && (
            <p className={css.more}>
              <Link to="/map">{t('alerts.all', { n: formatNumber(items.length, lang) })}</Link>
            </p>
          )}
        </>
      )}
    </section>
  );
}
