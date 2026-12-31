// The map of every place the twin has series for. On the left a tree of layers (kind of data, then
// field, then source) with a search and a "live only" switch, the event layers, and the places
// without a position; on the right, for a chosen place, its series and a chart.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link } from '../components/Link';
import type { Map as LeafletInstance } from 'leaflet';

import type { Schemas } from '../api/client';
import {
  useAlerts,
  useMissing,
  useExpected,
  useEntity,
  useEventDensities,
  useMe,
  useEventSummary,
  useEventTypes,
  useLatest,
  useMapBase,
  useMapField,
  useMapFields,
  useMapSites,
  useMapTraffic,
  useQuantities,
  useSources,
  type LongPeriod,
  type MapSite,
} from '../api/queries';
import { OfficialWarnings } from '../components/alerts/OfficialWarnings';
import { useOfficial } from '../components/alerts/useOfficial';
import { areaOf, byArea, SEVERITY_COLOUR } from '../components/board/official';
import { AlertIcon } from '../components/alerts/AlertIcon';
import { placeAsAlert } from '../components/alerts/missing';
import { detailOf, glyphOf, shapeOf, titleOfAlert } from '../components/alerts/kinds';
import { Attribution } from '../components/Attribution';
import { eventColour, quakeColour } from '../colours';
import { QuakeLegend } from '../components/overview/QuakeLegend';
import { colourOf, FAMILIES, familyOf, type Family } from '../components/catalogue/fields';
import {
  BASEMAPS,
  LeafletMap,
  type AlertMark,
  type Area,
  type Basemap,
  type Dot,
  type HeatCell,
  type TrafficDot,
} from '../components/map/Leaflet';
import { CutIcon } from '../components/cuts/CutIcon';
import { SOON, STATES } from '../components/cuts/cuts';
import { ROAD_MARKS } from '../components/roadWeather/glyphs';
import { RoadIcon } from '../components/roadWeather/RoadIcon';
import roadCss from '../components/roadWeather/roadWeather.module.css';
import { useRoadWeather } from '../components/roadWeather/useRoadWeather';
import { useCutPoints } from '../components/cuts/useCutPoints';
import { useCuts } from '../components/cuts/useCuts';
import { FieldLegend } from '../components/map/FieldLegend';
import { busy, fieldOf } from '../components/map/fields';
import { DOSE_LEVELS, doseColour, doseLevel, RADIATION_SOURCE } from '../components/map/radiation';
import cutCss from '../components/cuts/cuts.module.css';
import { lies, warned, type Focus } from '../components/map/focus';
import css from '../components/map/map.module.css';
import { TypeWord } from '../components/map/PlantSign';
import { inDrawingOrder, lookOf, PACES, slowOnes } from '../components/map/traffic';
import { impossible, insteadOf, LeftOut } from '../components/possible';
import { byFuel, listed, sampled, samplesOnly, told } from '../components/remarks';
import { SeriesChart } from '../components/SeriesChart';
import { Answer } from '../components/states';
import {
  formatAge,
  formatCount,
  formatInstant,
  formatLocalDay,
  formatNumber,
  formatTime,
  formatUnit,
  plainCode,
} from '../format';
import { useNow, useTheme } from '../hooks';
import { Icon } from '../shell/icons';
import { placeName } from '../placeName';

/** The kinds of series, as the tree's first level. */
const KIND_OF: Record<string, string> = {
  measured: 'measured',
  derived: 'measured',
  metadata: 'measured',
  forecast: 'models',
  model: 'models',
  satellite: 'satellite',
  statistic: 'statistics',
};
const KINDS = ['measured', 'satellite', 'models', 'statistics'];
/** Event layers in a fixed order; their colours are those of every page (colours.ts). */
const EVENT_LAYERS = [
  'lightning',
  'intervention',
  'road_event',
  'traffic_accident',
  'earthquake',
  'satellite_hotspot',
  'official_warning',
  'roadworks',
  'grid_outage',
  'power_cut',
];
/** The closed source of a layer: who may not see it gets no number there, as a 0 would read as "there are none". */
const CLOSED_SOURCE: Record<string, string> = {
  intervention: 'sos112',
  road_event: 'nap',
  roadworks: 'nap',
  grid_outage: 'entsoe',
  power_cut: 'power_cuts',
};
/** How far back the event layers go: the last days from the summary, longer from one answer per layer. */
const EVENT_PERIODS = ['day', 'week', 'month', 'year', 'years3', 'all'] as const;
type EventPeriod = (typeof EVENT_PERIODS)[number];
const LIVE_S = 48 * 3600;
const NO_NOTES: ReadonlyMap<number, string[]> = new Map();
const OFF_KEY = 'soca-map-off';
const BASE_KEY = 'soca-map-base';
const TRAFFIC_KEY = 'soca-map-traffic';
const PANEL_KEY = 'soca-map-panel';

/** The layer a group belongs to: its source, or the part of it that is of another field (`pc_fvg:meteo`). */
const layerOf = (g: MapSite['groups'][number]) => (g.domain ? `${g.source}:${g.domain}` : g.source);
const leaf = (g: MapSite['groups'][number]) => `${KIND_OF[g.kind] ?? 'measured'}|${layerOf(g)}`;
/** On the map of one area these wait until they are asked for: a city has hundreds of them, and they would cover its gauges and events. */
const CROWDS = new Set(['bike_share', 'gorenjska_bike', 'goriva', 'lpt_parking']);
const isLive = (s: MapSite, now: number) => s.last_ts != null && now - Date.parse(s.last_ts) < LIVE_S * 1000;

/** The layers switched off, as saved; null until someone chooses (then only measured places show). */
function readOff(key: string): Set<string> | null {
  try {
    const saved = localStorage.getItem(key);
    return saved == null ? null : new Set(JSON.parse(saved) as string[]);
  } catch {
    return null;
  }
}

type SeriesWithLatest = Schemas['SeriesWithLatest'];

function Drawer({ id, notes, onClose }: { id: number; notes?: string[]; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const entity = useEntity(id, lang);
  const quantities = useQuantities(lang);
  const [chosen, setChosen] = useState<number | null>(null);
  const [filter, setFilter] = useState('');
  const called = (s: SeriesWithLatest) =>
    listed(t, lang, s, quantities.data?.get(s.quantity ?? '')?.name, plainCode(s.variable ?? s.quantity ?? s.key));
  const name = (s: SeriesWithLatest) => called(s).name;

  return (
    <aside className={css.drawer} aria-label={t('map.place')}>
      <button type="button" className={css.close} onClick={onClose} aria-label={t('map.close')}>
        ×
      </button>
      <Answer query={entity}>
        {(data) => {
          const list = byFuel(
            [...data.series].sort(
              (a, b) => (b.last_ts ?? '').localeCompare(a.last_ts ?? '') || name(a).localeCompare(name(b), lang, { numeric: true }),
            ),
          );
          const q = filter.trim().toLowerCase();
          const shown = q ? list.filter((s) => `${name(s)} ${s.name ?? ''} ${s.key}`.toLowerCase().includes(q)) : list;
          const open = list.find((s) => s.series_id === chosen) ?? list[0];
          return (
            <>
              <h2 className={css.drawerTitle}>{placeName(data.name, t)}</h2>
              <p className={css.drawerSub}>
                <TypeWord type={data.type} kind={data.plant_kind} />
                {typeof data.attrs.water_body === 'string' && data.attrs.water_body && `, ${data.attrs.water_body}`}
                {data.lat != null &&
                  data.lon != null &&
                  `, ${formatNumber(data.lat, lang, 4)}° N ${formatNumber(data.lon, lang, 4)}° E`}{' '}
                <Link to={`/entities/${data.entity_id}`}>{t('map.openPlace')}</Link>
              </p>
              {notes && <p className={css.drawerSub}>{notes.join(', ')}</p>}
              {open && (
                <div className={css.chartCard}>
                  <div className={css.chartHead}>
                    <b>{name(open)}</b>
                    <Link to={`/series/${open.series_id}`}>{t('map.openSeries')}</Link>
                  </div>
                  <SeriesChart key={open.series_id} series={open} label={name(open)} />
                </div>
              )}
              <div className={css.seriesHead}>
                <h3>{t('map.seriesHere', { count: list.length, n: formatNumber(list.length, lang) })}</h3>
                {list.length > 8 && (
                  <input
                    type="search"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                    placeholder={t('map.filterSeries')}
                    aria-label={t('map.filterSeries')}
                  />
                )}
              </div>
              <ul className={css.seriesList}>
                {shown.map((s) => {
                  const unit = formatUnit(s.unit);
                  return (
                    <li key={s.series_id}>
                      <button
                        type="button"
                        aria-pressed={s.series_id === open?.series_id}
                        onClick={() => setChosen(s.series_id)}
                      >
                        <span className={css.seriesName}>{name(s)}</span>
                        <span className={css.seriesValue}>
                          {impossible(s.latest?.value, s.unit, quantities.data?.get(s.quantity ?? ''))
                            ? t(insteadOf(s.quantity))
                            : s.latest?.value != null
                              ? told(t, `${formatNumber(s.latest.value, lang)} ${unit}`, s.latest.remark)
                              : ''}
                        </span>
                        <span className={css.seriesMeta}>
                          {called(s).english && <span lang="en">{called(s).english}, </span>}
                          {s.source}
                          {s.last_ts
                            ? `, ${
                                sampled(s)
                                  ? t('value.lastSample', {
                                      time: formatInstant(s.last_ts, lang, s.time_label ?? undefined),
                                      age: formatAge((Date.now() - Date.parse(s.last_ts)) / 1000, lang),
                                    })
                                  : formatInstant(s.last_ts, lang, s.time_label ?? undefined)
                              }`
                            : ''}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </>
          );
        }}
      </Answer>
    </aside>
  );
}

/** The map of the country or, with a `focus`, of one area: then the places, lists and numbers are those of the area.
 * `brief`: on a page with other things, where the layers are put away until asked for and the page says whether the
 * neighbours belong to it. `fromFiles`: places whose values come from files, with what is told of them: they are not live. */
export function MapPage({ focus, brief = false, fromFiles = NO_NOTES, onMap }: { focus?: Focus; brief?: boolean; fromFiles?: ReadonlyMap<number, string[]>; onMap?: (map: LeafletInstance | null) => void } = {}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  const [theme] = useTheme();
  const [params, setParams] = useSearchParams();
  const selected = params.get('place') ? Number(params.get('place')) : null;
  const keyOf = (key: string) => (focus ? `${key}-${focus.key}` : key);
  const [wide, setWide] = useState(brief && !!focus?.around.length); // the neighbours of the area too
  const ids = useMemo(() => (focus ? [focus.own, ...(wide ? focus.around : [])] : undefined), [focus, wide]);
  const here = useCallback((at: { lon?: number | null; lat?: number | null }) => !focus || lies(focus, at, wide), [focus, wide]);
  const drawn = useMemo(() => focus && { ...focus, wide }, [focus, wide]);
  const { data: placed, isPending: sitesPending } = useMapSites(ids);
  // a larger area, such as a region, reaches into this one and may have its dot far outside: it is not a place here
  const sites = useMemo(() => ({ data: placed && { ...placed, sites: placed.sites.filter(here) }, isPending: sitesPending }), [placed, sitesPending, here]);
  const base = useMapBase();
  const sources = useSources(lang);
  const types = useEventTypes(lang);
  const [eventPeriod, setEventPeriod] = useState<EventPeriod>('day');
  const long: LongPeriod | null = eventPeriod === 'day' || eventPeriod === 'week' ? null : eventPeriod;
  const summary = useEventSummary(eventPeriod === 'week' ? 7 : 1, ids);
  // one quantity at a time over the whole country: two scales on each other cannot be read (D-024)
  const fields = useMapFields();
  const [fieldId, setFieldId] = useState<string | null>(null);
  const [fieldPeriod, setFieldPeriod] = useState<string>();
  const field = useMapField(fieldId, fieldPeriod);
  // open alerts: warnings of hazards for everybody; operators may add the alerts on the data
  const me = useMe();
  const operator = me.data?.role === 'operator' || me.data?.role === 'admin';
  const [showAlerts, setShowAlerts] = useState(true);
  const [dataAlerts, setDataAlerts] = useState(false);
  const alerts = useAlerts(operator && dataAlerts ? ['hazard', 'values'] : ['hazard'], lang, true, ids);
  const missing = useMissing(lang, operator && dataAlerts);

  const [offKey, baseKey, trafficKey] = [keyOf(OFF_KEY), keyOf(BASE_KEY), keyOf(TRAFFIC_KEY)];
  const [saved, setSaved] = useState<Set<string> | null>(() => readOff(keyOf(OFF_KEY)));
  const [open, setOpen] = useState<Set<string>>(() => new Set(['measured']));
  const [search, setSearch] = useState('');
  const [liveOnly, setLiveOnly] = useState(false);
  const [heat, setHeat] = useState<Set<string>>(new Set());
  const [seriousOnly, setSeriousOnly] = useState(false);
  const [cutsOn, setCutsOn] = useState(true); // there without being asked for, unlike the other events
  const [laterCuts, setLaterCuts] = useState(false);
  const [roadOn, setRoadOn] = useState(true); // so is dangerous weather on the roads
  const roads = useRoadWeather(!long && roadOn, ids);
  const road = useMemo(() => ({ ...roads, points: roads.points.filter(here) }), [roads, here]);
  const shownLayers = useMemo(() => EVENT_LAYERS.filter((g) => heat.has(g)), [heat]);
  const serious = useMemo(() => new Set(seriousOnly ? ['traffic_accident'] : []), [seriousOnly]);
  const densityData = useEventDensities(long ? shownLayers : [], long, serious, ids);
  const [basemap, setBasemap] = useState<Basemap>(() => {
    const b = localStorage.getItem(keyOf(BASE_KEY));
    return b && b in BASEMAPS ? (b as Basemap) : 'osm'; // OpenStreetMap unless chosen otherwise
  });
  useEffect(() => {
    if (saved) localStorage.setItem(offKey, JSON.stringify([...saved]));
  }, [saved, offKey]);
  useEffect(() => localStorage.setItem(baseKey, basemap), [basemap, baseKey]);

  // the layers panel can be put away, and the whole page can fill the screen (the browser's full screen;
  // where there is none, the page covers the window)
  const [panel, setPanel] = useState(() => !brief && localStorage.getItem(PANEL_KEY) !== 'hidden');
  useEffect(() => {
    if (!brief) localStorage.setItem(PANEL_KEY, panel ? 'shown' : 'hidden');
  }, [panel, brief]);
  const page = useRef<HTMLDivElement>(null);
  const [full, setFull] = useState(false);
  useEffect(() => {
    const seen = () => setFull(document.fullscreenElement === page.current && page.current != null);
    document.addEventListener('fullscreenchange', seen);
    return () => document.removeEventListener('fullscreenchange', seen);
  }, []);
  useEffect(() => {
    if (!full || document.fullscreenElement) return;
    const out = (e: KeyboardEvent) => e.key === 'Escape' && setFull(false);
    window.addEventListener('keydown', out);
    return () => window.removeEventListener('keydown', out);
  }, [full]);
  const toggleFull = () => {
    const el = page.current;
    if (document.fullscreenElement) void document.exitFullscreen();
    else if (full) setFull(false);
    else if (el?.requestFullscreen) el.requestFullscreen().catch(() => setFull(true));
    else setFull(true);
  };

  const domainOf = useMemo(() => new Map((sources.data?.items ?? []).map((s) => [s.name, s.domain])), [sources.data]);
  const titleOf = useMemo(() => new Map((sources.data?.items ?? []).map((s) => [s.name, s.title])), [sources.data]);
  const shortOf = (source: string) => t(`map.source.${source.replace(':', '_')}`, { defaultValue: titleOf.get(source) ?? source });
  const familyOfGroup = useCallback((g: MapSite['groups'][number]) => familyOf(g.domain ?? domainOf.get(g.source) ?? ''), [domainOf]);

  // the tree: kind → field → source, with how many places each holds
  const tree = useMemo(() => {
    const out = new Map<string, Map<Family, Map<string, number>>>();
    for (const s of [...(sites.data?.sites ?? []), ...(sites.data?.unplaced ?? [])])
      for (const g of s.groups) {
        const kind = KIND_OF[g.kind] ?? 'measured';
        const fam = familyOfGroup(g);
        const k = out.get(kind) ?? new Map<Family, Map<string, number>>();
        const f = k.get(fam) ?? new Map<string, number>();
        f.set(layerOf(g), (f.get(layerOf(g)) ?? 0) + 1);
        k.set(fam, f);
        out.set(kind, k);
      }
    return out;
  }, [sites.data, familyOfGroup]);

  // until chosen, models, satellites and statistics stay off: their grids would hide the stations
  const off = useMemo(() => {
    if (saved) return saved;
    const out = new Set<string>();
    for (const [kind, fams] of tree)
      if (kind !== 'measured')
        for (const srcs of fams.values()) for (const src of srcs.keys()) out.add(`${kind}|${src}`);
    if (focus) for (const srcs of tree.get('measured')?.values() ?? []) for (const src of srcs.keys()) if (CROWDS.has(src.split(':')[0]!)) out.add(`measured|${src}`);
    return out;
  }, [saved, tree, focus]);

  const q = search.trim().toLowerCase();
  const visibleGroup = useCallback((s: MapSite) => s.groups.find((g) => !off.has(leaf(g))), [off]);
  const passes = useCallback(
    (s: MapSite) =>
      (!q || s.name.toLowerCase().includes(q)) && (!liveOnly || (isLive(s, now) && !fromFiles.has(s.entity_id))) && visibleGroup(s) !== undefined,
    [q, liveOnly, now, visibleGroup, fromFiles],
  );

  // the radiation stations, for those who may see them, by the level of their newest reading
  const hasDose = tree.get('measured')?.has('radiation') ?? false;
  const dose = useLatest(hasDose ? 'dose_rate' : undefined);
  const doseAt = useMemo(() => new Map((dose.data?.items ?? []).map((r) => [r.entity_id, r])), [dose.data]);
  const doseCounts = useMemo(() => {
    const out = new Map<string, number>();
    for (const s of sites.data?.sites ?? [])
      if (s.groups.some((g) => g.source === RADIATION_SOURCE)) {
        const level = doseLevel(doseAt.get(s.entity_id));
        out.set(level, (out.get(level) ?? 0) + 1);
      }
    return out;
  }, [sites.data, doseAt]);

  const dots: Dot[] = useMemo(
    () =>
      // a place asked for in the address is shown whatever the layers say
      (sites.data?.sites ?? [])
        .filter((s) => passes(s) || s.entity_id === selected)
        .map((s) => {
          const g = visibleGroup(s) ?? s.groups[0]!;
          const reading = g.source === RADIATION_SOURCE && dose.data ? doseAt.get(s.entity_id) : undefined;
          const notes = fromFiles.get(s.entity_id);
          if (notes) return { id: s.entity_id, lon: s.lon!, lat: s.lat!, colour: 'var(--dim)', tip: [s.name, ...notes] };
          return {
            id: s.entity_id,
            lon: s.lon!,
            lat: s.lat!,
            colour:
              g.source === RADIATION_SOURCE && dose.data
                ? doseColour(doseLevel(reading))
                : colourOf(familyOfGroup(g)),
            tip: [
              s.name,
              reading?.value != null ? `${formatNumber(reading.value, lang, 0)} ${formatUnit(reading.unit)}` : '',
              t('map.seriesCount', { count: s.n_series, n: formatNumber(s.n_series, lang) }),
              s.last_ts ? t(samplesOnly(s.groups) ? 'map.lastSample' : 'map.newest', { age: formatAge((now - Date.parse(s.last_ts)) / 1000, lang) }) : '',
            ].filter(Boolean),
            hollow: samplesOnly(s.groups),
          };
        }),
    [sites.data, passes, visibleGroup, familyOfGroup, dose.data, doseAt, t, lang, now, selected, fromFiles],
  );
  const [showExpected, setShowExpected] = useState(true);
  const expected = useExpected(lang, ids);
  // a value outside its possible range says nothing of the place: no alert mark; the place itself stays
  const [alertItems, wrongPlaces] = useMemo(() => {
    const all = (alerts.data?.items ?? []).filter(here);
    const wrong = all.filter((a) => glyphOf(a) === 'range');
    // a station that sends nothing has one mark, not one per measurement
    const silent =
      operator && dataAlerts && missing.data
        ? [...missing.data.places, ...missing.data.sources.flatMap((s) => s.places)].map((p) => placeAsAlert(p, t)).filter(here)
        : [];
    return [[...all.filter((a) => glyphOf(a) !== 'range'), ...silent], new Set(wrong.map((a) => a.entity_id ?? a.subject)).size];
  }, [alerts.data, missing.data, operator, dataAlerts, t, here]);
  const coming = useMemo(() => (expected.data?.items ?? []).filter(here), [expected.data, here]);
  const marks: AlertMark[] = useMemo(
    () =>
      // what is expected lies under what is measured at the same place
      [...(showExpected ? coming : []), ...(showAlerts ? alertItems : [])]
        .filter((a) => a.lat != null && a.lon != null)
        .map((a) => ({
          id: a.alert_id,
          place: a.entity_id ?? null,
          lat: a.lat!,
          lon: a.lon!,
          level: a.level,
          shape: shapeOf(a),
          glyph: glyphOf(a),
          expected: !!a.expected,
          tip: [
            `${a.expected ? t('expected.short') : t(`chart.level.${a.level}`)}: ${a.title}`,
            detailOf(a, t, lang, now),
            a.expected ? '' : t('alerts.since', { age: formatAge((now - Date.parse(a.opened_at)) / 1000, lang) }),
          ].filter(Boolean),
        })),
    [showAlerts, showExpected, alertItems, coming, t, lang, now],
  );
  // ARSO's warnings are for areas: the outline in the colour of the warning, broken before it begins
  const [showOfficial, setShowOfficial] = useState(true);
  const official = useOfficial();
  const warnings = useMemo(
    () => (drawn ? official.items.filter((o) => warned(drawn, o.geometry)) : official.items),
    [official.items, drawn],
  );
  const warningCount = focus ? byArea(warnings).length : official.groups.length;
  const areas: Area[] = useMemo(
    () =>
      showOfficial
        ? byArea(warnings).map((group) => ({
            ids: group.map((o) => o.id),
            geometry: group[0]!.geometry,
            colour: SEVERITY_COLOUR[group[0]!.severity],
            dashed: group[0]!.announced,
            selected: false,
            tip: [
              t('arso.by', { what: areaOf(group[0]!, lang) }),
              ...group.map(
                (o) =>
                  `${t(`arso.kind.${o.hazard}`)}, ${t(`arso.severity.${o.severity}`)}, ` +
                  t(o.announced ? 'official.ahead' : 'official.until', {
                    from: formatTime(o.start, lang),
                    to: o.end ? formatTime(o.end, lang) : '',
                  }),
              ),
            ],
          }))
        : [],
    [showOfficial, warnings, t, lang],
  );
  const placesShown = useMemo(
    () =>
      (sites.data?.sites ?? [])
        .filter((s) => passes(s) || s.entity_id === selected)
        .sort((a, b) => a.name.localeCompare(b.name, lang)),
    [sites.data, passes, selected, lang],
  );
  const unplaced = useMemo(() => (sites.data?.unplaced ?? []).filter(passes), [sites.data, passes]);
  const liveCount = useMemo(() => (sites.data?.sites ?? []).filter((s) => isLive(s, now) && !fromFiles.has(s.entity_id)).length, [sites.data, now, fromFiles]);

  // traffic now: each direction of a counter against its usual speed, and the jams reported
  const [showTraffic, setShowTraffic] = useState(() => localStorage.getItem(trafficKey) === 'on');
  useEffect(() => localStorage.setItem(trafficKey, showTraffic ? 'on' : 'off'), [showTraffic, trafficKey]);
  const traffic = useMapTraffic().data;
  const counters = useMemo(() => (traffic?.counters ?? []).filter(here), [traffic, here]);
  const jams = useMemo(() => (traffic?.jams ?? []).filter(here), [traffic, here]);
  const slow = useMemo(() => slowOnes(counters), [counters]);
  const nameOfCounter = (c: (typeof counters)[number]) => [c.name, c.direction].filter(Boolean).join(', ');
  const speedOf = useCallback(
    (c: (typeof counters)[number]) =>
      c.speed != null && c.usual != null
        ? t('traffic.speed', { now: formatNumber(c.speed, lang, 0), usual: formatNumber(c.usual, lang, 0) })
        : '',
    [t, lang],
  );
  const flowDots: TrafficDot[] = useMemo(
    () =>
      showTraffic
        ? inDrawingOrder(counters).map((c) => ({
            place: c.entity_id,
            lon: c.lon,
            lat: c.lat,
            colour: lookOf(c.pace).colour,
            radius: lookOf(c.pace).radius,
            tip: [
              [c.name, c.direction].filter(Boolean).join(', '),
              t(`traffic.pace.${c.pace}`),
              speedOf(c),
              t('traffic.flow', { count: Math.round(c.flow), n: formatNumber(c.flow, lang, 0) }),
              formatAge((now - Date.parse(c.ts)) / 1000, lang),
            ].filter(Boolean),
          }))
        : [],
    [showTraffic, counters, speedOf, t, lang, now],
  );
  const jamText = useCallback(
    (j: (typeof jams)[number]) => (lang === 'sl' ? j.text_sl : j.text_en) ?? j.road ?? t('traffic.jam'),
    [lang, t],
  );
  const jamMarks: AlertMark[] = useMemo(
    () =>
      showTraffic
        ? jams.map((j) => ({
            id: -j.event_id,
            place: null,
            lat: j.lat,
            lon: j.lon,
            level: 'warning',
            shape: 'report',
            glyph: 'jam',
            tip: [
              t('traffic.jam'),
              jamText(j),
              t('alerts.since', { age: formatAge((now - Date.parse(j.start)) / 1000, lang) }),
            ],
          }))
        : [],
    [showTraffic, jams, jamText, t, lang, now],
  );
  const counted = useMemo(() => new Set(flowDots.map((d) => d.place)), [flowDots]);
  const plainDots = useMemo(
    () => (counted.size ? dots.filter((d) => !counted.has(d.id) || d.id === selected) : dots),
    [dots, counted, selected],
  );
  const allMarks = useMemo(() => [...jamMarks, ...marks], [jamMarks, marks]);

  // event layers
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
  const eventName = (code: string) => types.data?.get(code)?.name ?? plainCode(code);
  const eventTotals = useMemo(() => {
    const by = new Map<string, number>();
    for (const c of summary.data?.cells ?? []) by.set(groupOf(c.type), (by.get(groupOf(c.type)) ?? 0) + c.n);
    return by;
  }, [summary.data, groupOf]);
  // without access there is no answer to count: a 0 would read as "no cuts"
  const { may: mayCuts, celje, cuts: placedCuts, items: cutItems, known: cutsKnown, now: cutsNow } = useCuts({ on: !long, municipality: ids });
  const allCuts = useMemo(() => placedCuts.filter(here), [placedCuts, here]);
  const liveCuts = !long && mayCuts;
  const cuts = useMemo(
    () => (liveCuts && cutsOn ? allCuts.filter((c) => laterCuts || Date.parse(c.e.t_start) < cutsNow + SOON) : []),
    [allCuts, liveCuts, cutsOn, laterCuts, cutsNow],
  );
  const { points: cutPoints, words: cutWords } = useCutPoints(cuts);
  const unplacedCuts = liveCuts ? cutItems.length - placedCuts.length : 0;
  const cells: HeatCell[] = useMemo(() => {
    const found: { lon: number; lat: number; group: string; n: number; magnitude?: number | null }[] = [];
    if (long) {
      for (const d of densityData) for (const c of d?.cells ?? []) found.push({ ...c, group: d!.type });
    } else {
      const by = new Map<string, (typeof found)[number]>();
      for (const c of summary.data?.cells ?? []) {
        const group = groupOf(c.type);
        if (!heat.has(group) || group === 'power_cut') continue; // they have marks of their own
        const k = `${group}|${c.lon}|${c.lat}`;
        const cell = by.get(k) ?? { lon: c.lon, lat: c.lat, group, n: 0, magnitude: null };
        cell.n += c.n;
        if (c.magnitude != null) cell.magnitude = Math.max(cell.magnitude ?? -9, c.magnitude);
        by.set(k, cell);
      }
      found.push(...by.values());
    }
    // the strongest colour is for the busiest cells of a layer, not for its one record
    const counts = new Map<string, number[]>();
    for (const c of found) {
      const n = counts.get(c.group);
      if (n) n.push(c.n);
      else counts.set(c.group, [c.n]);
    }
    const top = new Map([...counts].map(([group, n]) => [group, busy(n)]));
    return found.map((c) => ({
      lon: c.lon,
      lat: c.lat,
      colour: c.group === 'earthquake' ? quakeColour(c.magnitude) : eventColour(c.group),
      strength: c.group === 'earthquake' ? 1 : Math.min(1, Math.sqrt(c.n / top.get(c.group)!)),
      tip: [
        eventName(c.group),
        t('overview.eventCount', { count: c.n, n: formatNumber(c.n, lang) }),
        c.magnitude != null ? `${t('overview.magnitude')} ${c.n > 1 ? '≤ ' : ''}${formatNumber(c.magnitude, lang, 1)}` : '',
      ].filter(Boolean),
    }));
    // eventName reads types.data, which groupOf already follows
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [summary.data, long, densityData, heat, groupOf, t, lang]);
  const cellDeg = (long ? densityData.find(Boolean)?.cell_deg : summary.data?.cell_deg) ?? 0.05;
  /** What is known of a layer's number: of a long period only once the layer is on. */
  const totalOf = (g: string) => {
    const cutsNumber = cutsKnown ? cutItems.length - (placedCuts.length - allCuts.length) : undefined;
    const n = long ? densityData.find((d) => d?.type === g)?.n : g === 'power_cut' ? cutsNumber : (eventTotals.get(g) ?? 0);
    const closed = CLOSED_SOURCE[g];
    return !n && closed && !domainOf.has(closed) ? undefined : n;
  };
  const police = long ? densityData.find((d) => d?.type === 'traffic_accident') : undefined;
  const picture = useMemo(
    () =>
      field.data && field.data.id === fieldId
        ? fieldOf(
            field.data,
            (v) => `${formatNumber(v, lang, field.data.unit === 'mm' ? 0 : 1)} ${formatUnit(field.data.unit)}`,
          )
        : undefined,
    [field.data, fieldId, lang],
  );

  const pick = useCallback(
    (id: number) =>
      setParams(
        (p) => {
          const next = new URLSearchParams(p);
          next.set('place', String(id));
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  const close = () => setParams({}, { replace: true });

  const toggle = (keys: string[], on: boolean) =>
    setSaved(() => {
      const next = new Set(off);
      for (const k of keys) {
        if (on) next.delete(k);
        else next.add(k);
      }
      return next;
    });
  const leavesOf = (kind: string, fam?: Family) =>
    [...(tree.get(kind) ?? new Map<Family, Map<string, number>>())]
      .filter(([f]) => !fam || f === fam)
      .flatMap(([, srcs]) => [...srcs.keys()].map((src) => `${kind}|${src}`));
  const allLeaves = KINDS.flatMap((k) => leavesOf(k));
  const state = (keys: string[]) => {
    const n = keys.filter((k) => !off.has(k)).length;
    return n === 0 ? 'off' : n === keys.length ? 'on' : 'some';
  };

  return (
    <div ref={page} className={css.page} data-panel={panel ? undefined : 'hidden'} data-brief={brief || undefined} data-full={full || undefined}>
      {!panel && (
        <div className={css.strip}>
          <button
            type="button"
            onClick={() => setPanel(true)}
            title={t('map.showPanel')}
            aria-label={t('map.showPanel')}
          >
            <Icon name="collapse" size={18} />
          </button>
          <span className={css.stripLabel} aria-hidden="true">
            {t('map.layers')}
          </span>
        </div>
      )}
      <aside className={css.side} aria-label={t('map.layers')} hidden={!panel}>
        <div className={css.sideHead}>
          {/* an area has its heading above the map */}
          {focus ? <span /> : <h1 className={css.title}>{t('map.title')}</h1>}
          <button
            type="button"
            className={css.minimize}
            onClick={() => setPanel(false)}
            title={t('map.hidePanel')}
            aria-label={t('map.hidePanel')}
          >
            <Icon name="collapse" size={18} />
          </button>
        </div>
        <input
          type="search"
          className={css.search}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t('map.search')}
          aria-label={t('map.search')}
        />
        <div className={css.actions}>
          <button type="button" onClick={() => toggle(allLeaves, true)}>
            {t('map.all')}
          </button>
          <button type="button" onClick={() => toggle(allLeaves, false)}>
            {t('map.none')}
          </button>
          <label className={css.live}>
            <input type="checkbox" checked={liveOnly} onChange={(e) => setLiveOnly(e.target.checked)} />
            {t('map.liveOnly', { n: formatNumber(liveCount, lang) })}
          </label>
        </div>
        <p className={css.shown}>{t('map.shown', { count: dots.length, n: formatNumber(dots.length, lang) })}</p>
        {dots.some((d) => d.hollow) && <p className={css.hint}>{t('map.hollow')}</p>}
        {focus && <p className={css.hint}>{t('orgMaps.recent')}</p>}
        {focus && focus.around.length > 0 && !brief && (
          <label className={css.check}>
            <input type="checkbox" checked={wide} onChange={(e) => setWide(e.target.checked)} />
            {t('orgMaps.wide')}
          </label>
        )}
        {/* the places on the map as a list, for the keyboard and screen readers (plan 15 step 24) */}
        <details className={css.asList}>
          <summary>{t('map.asList')}</summary>
          <ul className={css.unplaced}>
            {placesShown.slice(0, 300).map((s) => (
              <li key={s.entity_id}>
                <button type="button" aria-pressed={s.entity_id === selected} onClick={() => pick(s.entity_id)}>
                  <span className={css.srcName}>
                    {s.name}
                    {samplesOnly(s.groups) && s.last_ts
                      ? `, ${t('map.lastSample', { age: formatAge((now - Date.parse(s.last_ts)) / 1000, lang) })}`
                      : ''}
                  </span>
                  <span className={css.n}>{formatNumber(s.n_series, lang)}</span>
                </button>
              </li>
            ))}
          </ul>
          {placesShown.length > 300 && (
            <p className={css.hint}>{t('map.listMore', { n: formatNumber(placesShown.length - 300, lang) })}</p>
          )}
        </details>
        {!focus && titleOf.has('drinking_water') && (
          <p className={css.hint}>
            <Trans i18nKey="waterAreas.elsewhere">
              x<Link to="/objects?layer=water">x</Link>
            </Trans>
          </p>
        )}

        <section className={css.block} aria-labelledby="alerts-title">
          <h2 id="alerts-title">{t('alerts.title')}</h2>
          <label className={css.check}>
            <input type="checkbox" checked={showOfficial} onChange={(e) => setShowOfficial(e.target.checked)} />
            <span className={css.srcName}>{t('official.title')}</span>
            <span className={css.n}>{formatNumber(warningCount, lang)}</span>
          </label>
          <label className={css.check}>
            <input type="checkbox" checked={showAlerts} onChange={(e) => setShowAlerts(e.target.checked)} />
            <span className={css.srcName}>{t('alerts.onMap')}</span>
            <span className={css.n}>{formatNumber(alertItems.length, lang)}</span>
          </label>
          <label className={css.check}>
            <input type="checkbox" checked={showExpected} onChange={(e) => setShowExpected(e.target.checked)} />
            <span className={css.srcName}>{t('expected.title')}</span>
            <span className={css.n}>{formatNumber(coming.length, lang)}</span>
          </label>
          {operator && (
            <label className={css.check}>
              <input type="checkbox" checked={dataAlerts} onChange={(e) => setDataAlerts(e.target.checked)} />
              <span className={css.srcName}>{t('alerts.data')}</span>
            </label>
          )}
          {!focus && ( // the list is that of the whole country
            <div className={css.official}>
              <OfficialWarnings />
            </div>
          )}
          <LeftOut marked places={wrongPlaces} to="/alerts?class=values" />
          {alerts.isSuccess && alertItems.length === 0 && wrongPlaces === 0 && (
            <p className={css.hint}>{t('alerts.none')}</p>
          )}
          {alertItems.length > 0 && (
            <ul className={css.alerts}>
              {alertItems.slice(0, 100).map((a) => (
                <li key={a.alert_id}>
                  <button
                    type="button"
                    aria-pressed={a.entity_id != null && a.entity_id === selected}
                    disabled={a.entity_id == null}
                    onClick={() => a.entity_id != null && pick(a.entity_id)}
                  >
                    <AlertIcon shape={shapeOf(a)} glyph={glyphOf(a)} level={a.level} size={24} />
                    <span>{titleOfAlert(a, t)}</span>
                    <small>
                      {t(`chart.level.${a.level}`)}, {detailOf(a, t, lang, now)},{' '}
                      {t('alerts.since', { age: formatAge((now - Date.parse(a.opened_at)) / 1000, lang) })}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        {(counters.length > 0 || jams.length > 0) && (
          <section className={css.block} aria-labelledby="traffic-title">
            <h2 id="traffic-title">{t('traffic.title')}</h2>
            <label className={css.check}>
              <input type="checkbox" checked={showTraffic} onChange={(e) => setShowTraffic(e.target.checked)} />
              <span className={css.srcName}>{t('traffic.show')}</span>
              <span className={css.n}>{t('traffic.slowCount', { n: formatNumber(slow.length, lang) })}</span>
            </label>
            {showTraffic && (
              <>
                <ul className={css.paces} aria-label={t('map.legend')}>
                  {PACES.map((p) => (
                    <li key={p.pace}>
                      <i
                        style={{ width: 2 * p.radius, height: 2 * p.radius, background: p.colour }}
                        aria-hidden="true"
                      />
                      <span>{t(`traffic.pace.${p.pace}`)}</span>
                      <span className={css.n}>
                        {formatNumber(counters.filter((c) => c.pace === p.pace).length, lang)}
                      </span>
                    </li>
                  ))}
                  <li>
                    <AlertIcon shape="report" glyph="jam" level="warning" size={18} />
                    <span>{t('traffic.jam')}</span>
                    <span className={css.n}>{formatNumber(jams.length, lang)}</span>
                  </li>
                </ul>
                {(jams.length > 0 || slow.length > 0) && (
                  <ul className={css.alerts} aria-label={t('traffic.where')}>
                    {jams.map((j) => (
                      <li key={`j${j.event_id}`} className={css.jam}>
                        <AlertIcon shape="report" glyph="jam" level="warning" size={20} />
                        <span>{jamText(j)}</span>
                      </li>
                    ))}
                    {slow.slice(0, 50).map((c) => (
                      <li key={`${c.entity_id}|${c.direction}`}>
                        <button type="button" aria-pressed={c.entity_id === selected} onClick={() => pick(c.entity_id)}>
                          <i className={css.pace} style={{ background: lookOf(c.pace).colour }} aria-hidden="true" />
                          <span>{nameOfCounter(c)}</span>
                          <small>{speedOf(c)}</small>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <p className={css.hint}>{t('traffic.note')}</p>
                <Attribution credits={traffic?.attribution ?? []} />
              </>
            )}
          </section>
        )}

        <ul className={css.tree} role="tree" aria-label={t('map.layers')}>
          {KINDS.filter((k) => tree.has(k)).map((kind) => {
            const keys = leavesOf(kind);
            const expanded = open.has(kind);
            const fams = [...tree.get(kind)!].sort((a, b) => FAMILIES.indexOf(a[0]) - FAMILIES.indexOf(b[0]));
            return (
              <li key={kind} role="treeitem" aria-expanded={expanded} aria-selected={false}>
                <div className={css.row}>
                  <button
                    type="button"
                    className={css.twisty}
                    aria-label={t(expanded ? 'map.collapse' : 'map.expand')}
                    onClick={() =>
                      setOpen((o) => {
                        const n = new Set(o);
                        if (n.has(kind)) n.delete(kind);
                        else n.add(kind);
                        return n;
                      })
                    }
                  >
                    <span data-open={expanded || undefined}>›</span>
                  </button>
                  <label className={css.check}>
                    <input
                      type="checkbox"
                      checked={state(keys) !== 'off'}
                      ref={(el) => {
                        if (el) el.indeterminate = state(keys) === 'some';
                      }}
                      onChange={(e) => toggle(keys, e.target.checked)}
                    />
                    <b>{t(`map.kind.${kind}`)}</b>
                  </label>
                </div>
                {expanded && (
                  <ul role="group">
                    {fams.map(([fam, srcs]) => {
                      const fkeys = leavesOf(kind, fam);
                      return (
                        <li key={fam} role="treeitem" aria-selected={false}>
                          <label className={css.check}>
                            <input
                              type="checkbox"
                              checked={state(fkeys) !== 'off'}
                              ref={(el) => {
                                if (el) el.indeterminate = state(fkeys) === 'some';
                              }}
                              onChange={(e) => toggle(fkeys, e.target.checked)}
                            />
                            <span className={css.swatch} style={{ background: colourOf(fam) }} aria-hidden="true" />
                            {t(`field.${fam}`)}
                          </label>
                          <ul role="group">
                            {[...srcs]
                              .sort((a, b) => b[1] - a[1])
                              .map(([src, n]) => (
                                <li key={src} role="treeitem" aria-selected={false}>
                                  <label className={css.check} title={titleOf.get(src.split(':')[0]!) ?? src}>
                                    <input
                                      type="checkbox"
                                      checked={!off.has(`${kind}|${src}`)}
                                      onChange={(e) => toggle([`${kind}|${src}`], e.target.checked)}
                                    />
                                    <span className={css.srcName}>{shortOf(src)}</span>
                                    <span className={css.n}>{formatCount(n, lang)}</span>
                                  </label>
                                </li>
                              ))}
                          </ul>
                          {fam === 'radiation' && dose.data && (
                            <ul className={css.paces} aria-label={t('map.dose.legend')}>
                              {DOSE_LEVELS.filter((l) => l.level !== 'silent' || doseCounts.has(l.level)).map((l) => (
                                <li key={l.level}>
                                  <i style={{ width: 10, height: 10, background: l.colour }} aria-hidden="true" />
                                  <span>{t(`map.dose.${l.level}`)}</span>
                                  <span className={css.n}>{formatNumber(doseCounts.get(l.level) ?? 0, lang)}</span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>

        <section className={css.block}>
          <div className={css.blockHead}>
            <h2>{t('map.events')}</h2>
            <select
              className={css.period}
              aria-label={t('map.period')}
              value={eventPeriod}
              onChange={(e) => setEventPeriod(e.target.value as EventPeriod)}
            >
              {EVENT_PERIODS.map((p) => (
                <option key={p} value={p}>
                  {t(`map.periods.${p}`)}
                </option>
              ))}
            </select>
          </div>
          <ul className={css.heat}>
            {EVENT_LAYERS.filter((g) => types.data?.has(g)).map((g) => (
              <li key={g} data-none={totalOf(g) === 0 || undefined}>
                <label className={css.check}>
                  <input
                    type="checkbox"
                    checked={g === 'power_cut' && liveCuts ? cutsOn : heat.has(g)}
                    onChange={(e) =>
                      g === 'power_cut' && liveCuts ? setCutsOn(e.target.checked) : setHeat((h) => {
                        const n = new Set(h);
                        if (e.target.checked) n.add(g);
                        else n.delete(g);
                        return n;
                      })
                    }
                  />
                  <span
                    className={css.swatch}
                    style={{ background: eventColour(g) }}
                    aria-hidden="true"
                  />
                  <span className={css.srcName}>{eventName(g)}</span>
                  <span className={css.n}>{totalOf(g) === undefined ? '' : formatCount(totalOf(g)!, lang)}</span>
                </label>
                {g === 'road_event' && !long && road.may && (
                  <>
                    <label className={`${css.check} ${css.sub}`}>
                      <input type="checkbox" checked={roadOn} onChange={(e) => setRoadOn(e.target.checked)} />
                      <span className={css.srcName}>{t('map.roadWeather')}</span>
                      <span className={css.n}>{roadOn && (!focus || road.points.length > 0) ? formatCount(road.points.length, lang) : ''}</span>
                    </label>
                    {road.points.length > 0 && (
                      <ul className={roadCss.legend}>
                        {ROAD_MARKS.filter((k) => road.points.some((x) => x.kind === k)).map((k) => (
                          <li key={k}>
                            <RoadIcon kind={k} />
                            <span>{k === 'other' ? eventName('weather_condition') : t(`eventLine.weather.${k}`)}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </>
                )}
                {g === 'earthquake' && heat.has(g) && <QuakeLegend />}
                {g === 'satellite_hotspot' && heat.has(g) && <p className={css.hint}>{t('map.hotspots')}</p>}
                {g === 'power_cut' && liveCuts && cutsOn && (
                  <>
                    <ul className={cutCss.legend}>
                      {STATES.map((s) => (
                        <li key={s}>
                          <CutIcon state={s} />
                          <span>{t(`cuts.${s}`)}</span>
                        </li>
                      ))}
                      <li>
                        <CutIcon state="planned" near />
                        <span>{t('cuts.near')}</span>
                      </li>
                    </ul>
                    <label className={`${css.check} ${css.sub}`}>
                      <input type="checkbox" checked={laterCuts} onChange={(e) => setLaterCuts(e.target.checked)} />
                      <span className={css.srcName}>{t('cuts.later')}</span>
                    </label>
                  </>
                )}
                {g === 'power_cut' && (liveCuts ? cutsOn : heat.has(g)) && (
                  <p className={css.hint}>
                    {t(celje ? 'map.cutsAdmin' : mayCuts ? 'map.cutsMissing' : 'map.cutsHidden')}
                    {unplacedCuts > 0 && ` ${t('map.eventsUnplaced', { n: formatNumber(unplacedCuts, lang) })}`}
                  </p>
                )}
                {g === 'traffic_accident' && long && heat.has(g) && (
                  <label className={`${css.check} ${css.sub}`}>
                    <input type="checkbox" checked={seriousOnly} onChange={(e) => setSeriousOnly(e.target.checked)} />
                    <span className={css.srcName}>{t('map.seriousOnly')}</span>
                  </label>
                )}
              </li>
            ))}
          </ul>
          {police && police.start && (
            <p className={css.hint}>
              {t('map.policeUntil', { from: formatLocalDay(police.start, lang), to: formatLocalDay(police.end, lang) })}
              {police.unplaced > 0 && ` ${t('map.eventsUnplaced', { n: formatNumber(police.unplaced, lang) })}`}
            </p>
          )}
        </section>

        {(fields.data?.items.length ?? 0) > 0 && (
          <section className={css.block} aria-labelledby="fields-title">
            <h2 id="fields-title">{t('map.fields')}</h2>
            <ul className={css.heat}>
              {[null, ...fields.data!.items].map((f) => (
                <li key={f?.id ?? ''}>
                  <label className={css.check}>
                    <input
                      type="radio"
                      name="field"
                      checked={fieldId === (f?.id ?? null)}
                      onChange={() => {
                        setFieldId(f?.id ?? null);
                        setFieldPeriod(f?.periods[0]);
                      }}
                    />
                    <span className={css.srcName}>{f ? t(`map.field.${f.id}`) : t('map.noField')}</span>
                  </label>
                  {f && f.id === fieldId && f.periods.length > 1 && (
                    <select
                      className={`${css.period} ${css.sub}`}
                      aria-label={t('map.fieldPeriod')}
                      value={fieldPeriod}
                      onChange={(e) => setFieldPeriod(e.target.value)}
                    >
                      {[...f.periods].sort().map((p) => (
                        <option key={p} value={p}>
                          {t(`map.periods.${p}`)}
                        </option>
                      ))}
                    </select>
                  )}
                </li>
              ))}
            </ul>
            {field.isError && <p className={css.hint}>{t('map.fieldNone')}</p>}
          </section>
        )}

        {unplaced.length > 0 && (
          <section className={css.block}>
            <h2>{t('map.unplaced', { n: formatNumber(unplaced.length, lang) })}</h2>
            <p className={css.hint}>{t('map.unplacedHint')}</p>
            <ul className={css.unplaced}>
              {unplaced.slice(0, 200).map((s) => (
                <li key={s.entity_id}>
                  <button type="button" aria-pressed={s.entity_id === selected} onClick={() => pick(s.entity_id)}>
                    <span className={css.srcName}>{s.name}</span>
                    <span className={css.n}>{formatNumber(s.n_series, lang)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>

      <div className={css.mapArea}>
        <LeafletMap
          base={base.data}
          dots={plainDots}
          traffic={flowDots}
          alerts={allMarks}
          road={road.points}
          cuts={cutPoints}
          cutWords={cutWords}
          areas={areas}
          cells={cells}
          cellDeg={cellDeg}
          field={picture}
          selected={selected}
          basemap={basemap}
          dark={theme === 'dark'}
          onPick={pick}
          onMap={onMap}
          label={focus ? t('orgMaps.mapOf', { name: focus.name }) : t('map.title')}
          focus={drawn}
        />
        <div className={css.tools}>
          <button
            type="button"
            aria-pressed={full}
            onClick={toggleFull}
            title={t(full ? 'map.exitFull' : 'map.full')}
            aria-label={t(full ? 'map.exitFull' : 'map.full')}
          >
            <Icon name={full ? 'shrink' : 'expand'} size={18} />
          </button>
        </div>
        <div className={css.basemaps} role="group" aria-label={t('map.basemap')}>
          {(Object.keys(BASEMAPS) as Basemap[]).map((b) => (
            <button key={b} type="button" aria-pressed={basemap === b} onClick={() => setBasemap(b)}>
              {t(`map.base.${b}`)}
            </button>
          ))}
        </div>
        {fieldId && field.data && picture && <FieldLegend field={field.data} />}
        {sites.isPending && <p className={css.wait}>{t('state.loading')}</p>}
      </div>

      {selected != null && <Drawer key={selected} id={selected} notes={fromFiles.get(selected)} onClose={close} />}
    </div>
  );
}
