// The map of the things themselves, without any measurement: every type of entity the twin knows,
// drawn from vector tiles, with the networks and the flood zones. The panel counts each type, says
// where places are missing and which types there is nothing of yet; a click opens what is known.
import L from 'leaflet';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import type { Schemas } from '../api/client';
import { useEntity, useEntitySearch, useEntityTypes, useMapBase, useMapGrid, useMe, useSources, useWaterAreas, useWaterNow } from '../api/queries';
import { Attribution } from '../components/Attribution';
import { EntityDrawer } from '../components/map/EntityDrawer';
import { corners, FIRST, GROUPS, lookOf, SECTIONS_FROM, type Look } from '../components/map/entityKinds';
import { glyphOf, type Glyph } from '../components/map/glyphs';
import { GRID_TYPES } from '../components/map/grid';
import { GridPanel } from '../components/map/GridPanel';
import { GlyphPath, PlantSign, TypeWord } from '../components/map/PlantSign';
import { PLANT_KINDS, PLANT_TYPES, typeWord, type PlantKind } from '../components/map/plants';
import own from '../components/map/entityMap.module.css';
import { FLOODS_FROM, floodTiles, type Flood } from '../components/map/floodZones';
import { BASEMAPS, LeafletMap, resolve, tipOf, type Basemap } from '../components/map/Leaflet';
import { lies, type Focus } from '../components/map/focus';
import css from '../components/map/map.module.css';
import { useEntityLayer } from '../components/map/useEntityLayer';
import { useGridLayer } from '../components/map/useGridLayer';
import { VectorTiles } from '../components/map/vectorTiles';
import { placesOf, type WaterArea, type WaterPlace } from '../components/map/waterPlaces';
import { WaterAreaDrawer, WaterAreasPanel, type WaterChoice } from '../components/map/WaterAreas';
import { useWaterAreaLayer } from '../components/map/useWaterAreaLayer';
import { Answer } from '../components/states';
import { formatCount, formatNumber, plainCode } from '../format';
import { useTheme } from '../hooks';
import { Icon } from '../shell/icons';
import { placeName } from '../placeName';

type EntityType = Schemas['EntityType'];

const ON_KEY = 'soca-objects-on';
/** types that came later, each with the key that says it was added once to what somebody had chosen before */
const LATER: [key: string, types: string[]][] = [
  ['soca-objects-lakes', ['water_body']],
  ['soca-objects-plants', ['small_power_plant', 'airfield']],
];
/** the kinds of power plants that somebody switched off */
const PLANTS_OFF_KEY = 'soca-objects-plants-off';
const BASE_KEY = 'soca-objects-base';
const NETWORKS = ['roads', 'rivers'] as const;
type Network = (typeof NETWORKS)[number];
const FLOODS: Flood[] = ['Q10', 'Q100', 'Q500', 'valid'];
const NETWORK_COLOUR: Record<Network, string> = { roads: 'var(--dim)', rivers: 'var(--seq-4)' };
const NONE: never[] = [];
const WATER_AREA = 'drinking_water_area';
const NO_PLACES: WaterPlace[] = [];
const NO_AREAS: WaterArea[] = [];
const WATER_PANE = 'water-today';
const LAKE_M = 11_000; // the width of the map that holds the whole of Lake Cerknica

/** A river's line by its width class: from afar thin and alike, as there are many; nearer as wide as the river. */
function riverWidth(widthClass: number, zoom: number): number {
  if (zoom < 9) return 0.4 + 0.1 * widthClass;
  if (zoom < 11) return 0.5 + 0.2 * widthClass;
  return 0.6 + 0.4 * widthClass;
}

/** What a municipality sees first: also what it looks after itself, and the lines by which one finds one's way. */
const FIRST_IN_AREA = [...FIRST, 'pharmacy', 'bridge', 'watercourse', 'school'];
/** Parts of the supply of drinking water: on the map of an area for admins only. */
const NOT_IN_AREA = new Set(['water_source', 'water_treatment', 'reservoir']);

function readOn(key: string, first: string[]): Set<string> {
  try {
    const saved = localStorage.getItem(key);
    if (saved) {
      const on = new Set(JSON.parse(saved) as string[]);
      // who switched everything off wants an empty map
      if (on.size > 0) for (const [key, types] of LATER) if (!localStorage.getItem(key)) types.forEach((x) => on.add(x));
      return PLANT_TYPES.some((x) => on.has(x)) ? changed(on, PLANT_TYPES, true) : on; // one switch for both
    }
  } catch {
    // what is saved cannot be read: start as a first visit
  }
  return new Set(first);
}

function readPlantsOff(key: string): Set<PlantKind> {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? '[]') as PlantKind[];
    return new Set(saved.filter((k) => PLANT_KINDS.includes(k)));
  } catch {
    return new Set();
  }
}

/** The same set with some members put in or taken out. */
function changed<T>(old: Set<T>, members: T[], yes: boolean): Set<T> {
  const next = new Set(old);
  for (const m of members) {
    if (yes) next.add(m);
    else next.delete(m);
  }
  return next;
}

/** The sign of a type in the list: the same symbol, shape and colour as on the map. */
function Sign({ look, kind, glyph }: { look: Look; kind: string; glyph?: Glyph }) {
  const outline = corners(look.shape, 8, 8, 5);
  const dash = look.dash?.map((d) => d / 2).join(' ');
  return (
    <svg width="18" height="18" viewBox="0 0 16 16" aria-hidden="true" className={own.sign}>
      {glyph ? (
        <GlyphPath glyph={glyph} colour={look.colour} />
      ) : kind === 'line' ? (
        <path d="M1 12 6 5l4 5 5-7" fill="none" stroke={look.colour} strokeWidth="2.2" strokeDasharray={dash} />
      ) : kind === 'polygon' ? (
        <rect
          x="2"
          y="3"
          width="12"
          height="10"
          rx="1.5"
          fill={look.colour}
          fillOpacity="0.18"
          stroke={look.colour}
          strokeWidth="1.5"
          strokeDasharray={dash}
        />
      ) : outline ? (
        <polygon points={outline.map((p) => p.join(',')).join(' ')} fill={look.colour} />
      ) : (
        <circle
          cx="8"
          cy="8"
          r="4.6"
          fill={look.shape === 'ring' ? 'none' : look.colour}
          stroke={look.colour}
          strokeWidth={look.shape === 'ring' ? 2 : 0}
        />
      )}
    </svg>
  );
}

/** The map of the objects of the country or, with a `focus`, of one area. Then the types and their
 * numbers are those of the area. */
export function EntityMapPage({ focus }: { focus?: Focus } = {}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [theme] = useTheme();
  const dark = theme === 'dark';
  const [params, setParams] = useSearchParams();
  const selected = params.get('entity') ? Number(params.get('entity')) : null;
  // the electricity grid by itself, a view of its own with an address of its own
  const grid = !focus && params.get('view') === 'grid';
  const gridData = useMapGrid(grid);
  /** Where the page goes: the view and the layer stay as they are unless told otherwise, the chosen object does not. */
  const go = useCallback(
    (to: { entity?: number; grid?: boolean; water?: boolean }) =>
      setParams(
        (now) => ({
          ...((to.grid ?? now.get('view') === 'grid') && { view: 'grid' }),
          ...((to.water ?? now.get('layer') === 'water') && { layer: 'water' }),
          ...(to.entity != null && { entity: String(to.entity) }),
        }),
        { replace: true },
      ),
    [setParams],
  );
  const ids = useMemo(() => (focus ? [focus.own] : undefined), [focus]);
  const types = useEntityTypes(lang, ids);
  const admin = useMe().data?.role === 'admin';
  const hides = useCallback((code: string) => focus != null && !admin && NOT_IN_AREA.has(code), [focus, admin]);
  const known = useMemo(
    () => (types.data?.items ?? []).filter((x) => !focus || (x.n_placed > 0 && !hides(x.code))),
    [types.data, focus, hides],
  );
  const Title = focus ? 'h2' : 'h1'; // the area has a heading of its own above
  const keyOf = (key: string) => (focus ? `${key}-${focus.key}` : key);
  const [onKey, plantsKey, baseKey] = [keyOf(ON_KEY), keyOf(PLANTS_OFF_KEY), keyOf(BASE_KEY)];
  const first = focus ? FIRST_IN_AREA : FIRST;
  const base = useMapBase();

  const [on, setOn] = useState(() => readOn(onKey, first));
  const [plantsOff, setPlantsOff] = useState(() => readPlantsOff(plantsKey));
  const [plantsOpen, setPlantsOpen] = useState(true);
  const [networks, setNetworks] = useState<Set<Network>>(() => new Set(focus ? ['roads'] : []));
  const [flood, setFlood] = useState<Flood | null>(null);
  const sources = useSources(lang);
  const mayWater = sources.data?.items.some((s) => s.name === 'drinking_water') ?? false;
  // the samples of drinking water: in the address, so that other pages can lead to them
  const waterOn = params.get('layer') === 'water';
  /** the supply areas of the chosen mark, or the one from a list, and which of them is open */
  const [water, setWater] = useState<{ ids: number[]; open: number | null } | null>(null);
  // who comes by an address with the layer on sees its switch and its key, not the top of a long list
  const cameFor = useRef(waterOn);
  const toLayer = useCallback((el: HTMLElement | null) => {
    if (el && cameFor.current) el.scrollIntoView({ block: 'start' });
    if (el) cameFor.current = false;
  }, []);
  const waterAreas = useWaterAreas(mayWater && waterOn);
  const waterItems = useMemo(
    () => (focus ? waterAreas.data?.items.filter((a) => lies(focus, a)) : waterAreas.data?.items) ?? NO_AREAS,
    [waterAreas.data, focus],
  );
  const [folded, setFolded] = useState<Set<string>>(new Set(['measuring']));
  const [search, setSearch] = useState('');
  const [basemap, setBasemap] = useState<Basemap>(() => {
    const b = localStorage.getItem(baseKey);
    return b && b in BASEMAPS ? (b as Basemap) : 'muted'; // a quiet ground: the colours are the objects'
  });
  useEffect(() => {
    localStorage.setItem(onKey, JSON.stringify([...on]));
    if (onKey === ON_KEY) for (const [key] of LATER) localStorage.setItem(key, '1');
  }, [on, onKey]);
  useEffect(() => localStorage.setItem(plantsKey, JSON.stringify([...plantsOff].sort())), [plantsOff, plantsKey]);
  useEffect(() => localStorage.setItem(baseKey, basemap), [basemap, baseKey]);

  const byCode = useMemo(() => new Map(known.map((x) => [x.code, x])), [known]);
  const nameOf = useCallback((code: string) => byCode.get(code)?.name ?? plainCode(code), [byCode]);
  // the two types of power plants are one line of the list, which opens into the kinds
  const plants = useMemo(() => {
    const both = PLANT_TYPES.flatMap((c) => byCode.get(c) ?? []);
    const count = new Map<PlantKind, number>();
    for (const k of both.flatMap((x) => x.kinds ?? [])) if (k.n_placed > 0) count.set(k.code, (count.get(k.code) ?? 0) + k.n_placed);
    const add = (n: (x: EntityType) => number) => both.reduce((s, x) => s + n(x), 0);
    return { n: add((x) => x.n), placed: add((x) => x.n_placed), count, kinds: PLANT_KINDS.filter((k) => count.has(k)) };
  }, [byCode]);
  const plantsOn = PLANT_TYPES.some((c) => on.has(c)) ? plants.kinds.filter((k) => !plantsOff.has(k)) : [];
  /** Shows these kinds of plants and no others; of none the types are off, and all kinds come back with them. */
  const showPlants = (kinds: PlantKind[]) => {
    setPlantsOff(new Set(kinds.length > 0 ? plants.kinds.filter((k) => !kinds.includes(k)) : []));
    setOn((o) => changed(o, PLANT_TYPES, kinds.length > 0));
  };
  const groups = useMemo(() => {
    const some = known.filter((x) => x.n > 0);
    return GROUPS.map((g) => {
      const place = (x: EntityType) => (g.types.includes(x.code) ? g.types.indexOf(x.code) : g.types.length);
      return {
        id: g.id,
        types: some.filter((x) => lookOf(x.code).group === g.id && !(mayWater && x.code === WATER_AREA)) // a layer of its own below
          .sort((a, b) => place(a) - place(b)),
      };
    }).filter((g) => g.types.length > 0);
  }, [known, mayWater]);
  const missing = useMemo(
    () =>
      (types.data?.items ?? [])
        .filter((x) => x.n === 0)
        .map((x) => x.name ?? x.code)
        .sort((a, b) => a.localeCompare(b, lang)),
    [types.data, lang],
  );
  // only types that have places are asked for, in a fixed order: the same choice is the same address
  const shown = useMemo(() => [...on].filter((c) => (byCode.get(c)?.n_placed ?? 0) > 0).sort(), [on, byCode]);
  const hidden = shown.some((c) => PLANT_TYPES.includes(c))
    ? [...plantsOff].reduce((n, k) => n + (plants.count.get(k) ?? 0), 0)
    : 0;
  const total = shown.reduce((n, c) => n + byCode.get(c)!.n_placed, 0) - hidden;
  const off = [...plantsOff].sort().join(',');
  const credits = useMemo(() => {
    const names = new Set(shown.flatMap((c) => byCode.get(c)!.sources ?? []));
    for (const n of types.data?.networks ?? [])
      if (n.layer === 'floods' ? flood : networks.has(n.layer)) n.sources?.forEach((s) => names.add(s));
    return (types.data?.attribution ?? []).filter((c) => names.has(c.source));
  }, [shown, byCode, types.data, flood, networks]);

  // ---- the map
  const [map, setMap] = useState<L.Map | null>(null);
  const [zoom, setZoom] = useState(8);
  useEffect(() => {
    if (!map) return;
    const seen = () => setZoom(map.getZoom());
    seen();
    map.on('zoomend', seen);
    return () => {
      map.off('zoomend', seen);
    };
  }, [map]);

  // areas in a layer of their own, under the rest: they are heavy, and need not be asked for again
  // when another type is switched on
  const list = (areas: boolean) => shown.filter((c) => (lookOf(c).group === 'areas') === areas).join(',');
  const areas = useEntityLayer(map, grid ? '' : list(true), { dark, chosen: selected, zIndex: 3, within: focus?.own });
  const things = useEntityLayer(map, grid ? '' : list(false), { dark, chosen: selected, zIndex: 4, plantsOff: off, within: focus?.own });
  const thingAt = useCallback(
    (m: L.Map, where: L.LatLng) => things.layer.current?.at(m, where) ?? areas.layer.current?.at(m, where) ?? null,
    [things.layer, areas.layer],
  );

  // the theme decides what the colours are, so the layers are made again with it
  useEffect(() => {
    if (!map || grid) return;
    const within = focus?.own;
    const el = map.getContainer();
    const halo = dark ? '#131e27' : '#ffffff';
    const layers: L.Layer[] = [];
    if (flood) layers.push(floodTiles(flood, el, dark, { within }));
    for (const n of NETWORKS) {
      if (!networks.has(n)) continue;
      const colour = resolve(NETWORK_COLOUR[n], el);
      const roadWidth = (cls: number) => (cls <= 2 ? 2.4 : cls <= 7 ? 1.4 : 0.8);
      layers.push(
        new VectorTiles(
          {
            url: (z, x, y) => `/api/v1/tiles/${n}/${z}/${x}/${y}.mvt${within == null ? '' : `?municipality=${within}`}`,
            style: (p, zoom) => ({
              colour,
              shape: 'circle',
              width: n === 'roads' ? roadWidth(Number(p.class)) : riverWidth(Number(p.width_class ?? 0), zoom),
              fill: 0,
            }),
            halo,
          },
          { pane: 'overlayPane', zIndex: 2 },
        ),
      );
    }
    layers.forEach((l) => l.addTo(map));
    return () => layers.forEach((l) => l.remove());
  }, [map, networks, flood, dark, grid, focus?.own]);

  const pick = useCallback(
    (id: number) => {
      setWater(null);
      go({ entity: id });
    },
    [go],
  );
  const close = () => {
    setWater(null);
    go({});
  };
  const waterPlaces = useMemo(
    () => (!grid && waterOn && waterAreas.data ? placesOf(waterItems) : NO_PLACES),
    [grid, waterOn, waterAreas.data, waterItems],
  );
  const pickWater = useCallback(
    (ids: number[]) => {
      go({ water: true });
      setWater({ ids, open: ids.length === 1 ? ids[0]! : null });
    },
    [go],
  );
  const pickPlace = useCallback((p: WaterPlace) => pickWater(p.areas.map((a) => a.entity_id)), [pickWater]);
  const waterChoice = useMemo<WaterChoice | null>(() => {
    if (!water || !waterAreas.data) return null;
    const byId = new Map(waterItems.map((a) => [a.entity_id, a]));
    return { areas: water.ids.flatMap((id) => byId.get(id) ?? []), open: water.open == null ? null : byId.get(water.open) ?? null };
  }, [water, waterAreas.data, waterItems]);
  const waterAt = waterChoice?.areas[0];
  useWaterAreaLayer(map, waterPlaces, { chosen: waterAt ? `${waterAt.lat},${waterAt.lon}` : null, onPick: pickPlace });
  const pickFromList = (a: WaterArea) => {
    pickWater([a.entity_id]);
    if (map && a.lat != null && a.lon != null && !map.getBounds().pad(-0.1).contains([a.lat, a.lon])) map.panTo([a.lat, a.lon]);
  };
  useGridLayer(map, grid ? gridData.data : undefined, { dark, chosen: selected, onPick: pick });

  // what is under the pointer
  useEffect(() => {
    if (!map || grid) return;
    const tip = L.tooltip({ direction: 'top', offset: [0, -8], className: css.leafTip });
    let frame = 0;
    const over = ({ latlng }: L.LeafletMouseEvent) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const found = thingAt(map, latlng);
        map.getContainer().style.cursor = found ? 'pointer' : '';
        if (!found) return void tip.remove();
        const type = String(found.props.type);
        const lines = [placeName(String(found.props.name ?? ''), t), typeWord(t, type, found.props.plant as string | undefined, nameOf)];
        if (typeof found.props.mw === 'number') lines.push(t('entityMap.megawatts', { n: formatNumber(found.props.mw, lang, 3) }));
        if (type === 'supply_area') lines.push(t('entityMap.supplyHint'));
        tip.setLatLng(latlng).setContent(tipOf(lines)).addTo(map);
      });
    };
    const out = () => {
      cancelAnimationFrame(frame);
      tip.remove();
    };
    const click = ({ latlng }: L.LeafletMouseEvent) => {
      const found = thingAt(map, latlng);
      if (found) pick(Number(found.props.id));
    };
    map.on('mousemove', over).on('mouseout movestart', out).on('click', click);
    return () => {
      map.off('mousemove', over).off('mouseout movestart', out).off('click', click);
      out();
    };
  }, [map, nameOf, pick, thingAt, t, lang, grid]);

  // a chosen object is brought into view, and its type is shown while it is chosen
  const entity = useEntity(selected ?? 0, lang, selected != null);
  const { lat, lon, type, plant_kind: kind } = entity.data ?? {};
  const comesAndGoes = entity.data?.attrs.water_today === true;
  useEffect(() => {
    if (grid) {
      // what is not part of the grid is shown among all objects
      if (selected != null && type && !GRID_TYPES.includes(type)) go({ entity: selected, grid: false });
      return;
    }
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the type is known only once the answer is here
    if (selected != null && type) setOn((o) => (o.has(type) ? o : changed(o, PLANT_TYPES.includes(type) ? PLANT_TYPES : [type], true)));
    if (selected != null && kind) setPlantsOff((o) => (o.has(kind) ? changed(o, [kind], false) : o));
  }, [type, kind, selected, grid, go]);
  useEffect(() => {
    if (!map || lat == null || lon == null) return;
    // the water of such a lake is to be seen, not only where the lake is
    if (comesAndGoes) {
      map.invalidateSize(); // the panel beside the map has just opened
      map.fitBounds(L.latLng(lat, lon).toBounds(LAKE_M), { maxZoom: 13 });
    } else if (!map.getBounds().pad(-0.1).contains([lat, lon])) map.panTo([lat, lon]);
  }, [map, lat, lon, comesAndGoes]);

  // the water that is there now, over the largest extent of a lake that comes and goes
  const waterNow = useWaterNow(selected ?? 0, selected != null && comesAndGoes);
  const outline = waterNow.data?.outline;
  useEffect(() => {
    if (!map || !outline) return;
    const colour = resolve('var(--obj-lake)', map.getContainer());
    // above the tiles of the objects, under what is written on the map; clicks belong to the objects
    const pane = map.getPane(WATER_PANE) ?? map.createPane(WATER_PANE);
    pane.style.zIndex = '410';
    pane.style.pointerEvents = 'none';
    const renderer = L.svg({ pane: WATER_PANE });
    const shape: L.GeoJSONOptions & L.PathOptions = {
      pane: WATER_PANE,
      renderer,
      interactive: false,
      style: { color: colour, weight: 1.5, fillColor: colour, fillOpacity: 0.55 },
    };
    const drawn = L.geoJSON(outline as unknown as GeoJSON.GeoJsonObject, shape).addTo(map);
    return () => {
      drawn.remove();
      renderer.remove();
    };
  }, [map, outline, dark]);

  const word = search.trim();
  const found = useEntitySearch(word, lang, ids);
  const foundItems = (found.data?.items ?? []).filter((e) => !hides(e.type));
  const pickFound = (e: { entity_id: number; type: string }) => {
    if (grid || e.type !== WATER_AREA || !mayWater) return pick(e.entity_id);
    pickWater([e.entity_id]);
  };
  // an area that has no recent sample is not in the layer: its general box
  const other = selected ?? (water && waterChoice && !waterAt ? water.ids[0]! : null);
  const [full, setFull] = useState(false);
  useEffect(() => {
    if (!full) return;
    const out = (e: KeyboardEvent) => e.key === 'Escape' && setFull(false);
    window.addEventListener('keydown', out);
    return () => window.removeEventListener('keydown', out);
  }, [full]);

  return (
    <div className={css.page} data-full={full || undefined}>
      <aside className={css.side} aria-label={t('entityMap.title')}>
        <Title className={css.title}>{t('entityMap.title')}</Title>
        <p className={css.hint}>{focus ? t('orgMaps.objectsAbout', { name: focus.name }) : t('entityMap.about')}</p>
        {!focus && <div className={own.views} role="group" aria-label={t('grid.views')}>
          <button type="button" aria-pressed={!grid} onClick={() => go({ grid: false })}>
            {t('grid.allObjects')}
          </button>
          <button type="button" aria-pressed={grid} onClick={() => {
              setWater(null);
              go({ grid: true });
            }}>
            {t('grid.title')}
          </button>
        </div>}
        <input
          type="search"
          className={css.search}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t('entityMap.search')}
          aria-label={t('entityMap.search')}
        />
        {word.length >= 2 && found.data && (
          <ul className={`${css.unplaced} ${own.found}`} aria-label={t('entityMap.found')}>
            {foundItems.map((e) => (
              <li key={e.entity_id}>
                <button type="button" aria-pressed={e.entity_id === selected} onClick={() => pickFound(e)}>
                  <span className={css.srcName}>{placeName(e.name, t)}</span>
                  <span className={css.n}>
                    <TypeWord type={e.type} kind={e.plant_kind} nameOf={nameOf} />
                  </span>
                </button>
              </li>
            ))}
            {foundItems.length === 0 && <li className={css.hint}>{t('entityMap.notFound')}</li>}
          </ul>
        )}
        {grid ? (
          <GridPanel chosen={selected} onPick={pick} />
        ) : (
        <Answer query={types}>
          {() => (
            <>
              <div className={css.actions}>
                <button type="button" onClick={() => setOn(new Set(first))}>
                  {t('entityMap.first')}
                </button>
                <button type="button" onClick={() => setOn(new Set())}>
                  {t('map.none')}
                </button>
              </div>
              <p className={css.shown}>{t('entityMap.shown', { count: total, n: formatCount(total, lang) })}</p>
              {groups.map((g) => {
                const codes = g.types.filter((x) => x.n_placed > 0).map((x) => x.code);
                const n = codes.filter((c) => on.has(c)).length;
                const isOpen = !folded.has(g.id);
                const title = t(`entityMap.group.${g.id}`);
                return (
                  <section key={g.id} className={own.group} aria-label={title}>
                    <div className={css.row}>
                      <button
                        type="button"
                        className={css.twisty}
                        aria-expanded={isOpen}
                        aria-label={`${t(isOpen ? 'map.collapse' : 'map.expand')}: ${title}`}
                        onClick={() => setFolded((f) => changed(f, [g.id], isOpen))}
                      >
                        <span data-open={isOpen || undefined}>›</span>
                      </button>
                      <label className={css.check}>
                        <input
                          type="checkbox"
                          disabled={codes.length === 0}
                          checked={n > 0}
                          ref={(el) => {
                            if (el) el.indeterminate = n > 0 && n < codes.length;
                          }}
                          onChange={(e) => setOn((o) => changed(o, codes, e.target.checked))}
                        />
                        <b>{title}</b>
                      </label>
                    </div>
                    {isOpen && (
                      <ul className={own.types}>
                        {g.types.map((x) => (
                          PLANT_TYPES.includes(x.code) && plants.kinds.length > 0 ? (
                            x.code === g.types.find((y) => PLANT_TYPES.includes(y.code))?.code && (
                              <li key="plants">
                                <div className={own.plants}>
                                  <button
                                    type="button"
                                    className={css.twisty}
                                    aria-expanded={plantsOpen}
                                    aria-label={`${t(plantsOpen ? 'map.collapse' : 'map.expand')}: ${t('entityMap.plants')}`}
                                    onClick={() => setPlantsOpen((o) => !o)}
                                  >
                                    <span data-open={plantsOpen || undefined}>›</span>
                                  </button>
                                  <label className={css.check}>
                                    <input
                                      type="checkbox"
                                      checked={plantsOn.length > 0}
                                      ref={(el) => {
                                        if (el) el.indeterminate = plantsOn.length > 0 && plantsOn.length < plants.kinds.length;
                                      }}
                                      onChange={(e) => showPlants(e.target.checked ? plants.kinds : [])}
                                    />
                                    <span className={css.srcName}>{t('entityMap.plants')}</span>
                                    <span className={css.n}>{formatCount(plants.placed, lang)}</span>
                                  </label>
                                </div>
                                {plantsOpen && (
                                  <ul className={own.kinds}>
                                    {plants.kinds.map((k) => (
                                      <li key={k}>
                                        <label className={css.check}>
                                          <input
                                            type="checkbox"
                                            checked={plantsOn.includes(k)}
                                            onChange={(e) =>
                                              showPlants(e.target.checked ? [...plantsOn, k] : plantsOn.filter((y) => y !== k))
                                            }
                                          />
                                          <PlantSign kind={k} />
                                          <span className={css.srcName}>{t(`plantKinds.${k}`)}</span>
                                          <span className={css.n}>{formatCount(plants.count.get(k)!, lang)}</span>
                                        </label>
                                      </li>
                                    ))}
                                  </ul>
                                )}
                                {!focus && <p className={own.lack}>{t('entityMap.plantsHint')}</p>}
                                {plants.placed < plants.n && (
                                  <p className={own.lack}>
                                    {t('entityMap.unplaced', { n: formatCount(plants.n - plants.placed, lang) })}
                                  </p>
                                )}
                              </li>
                            )
                          ) : (
                          <li key={x.code}>
                            <label className={css.check} data-off={x.n_placed === 0 || undefined}>
                              <input
                                type="checkbox"
                                disabled={x.n_placed === 0}
                                checked={x.n_placed > 0 && on.has(x.code)}
                                onChange={(e) => setOn((o) => changed(o, [x.code], e.target.checked))}
                              />
                              <Sign look={lookOf(x.code)} kind={x.geom_kind} glyph={glyphOf(x.code)} />
                              <span className={css.srcName}>{x.name}</span>
                              <span className={css.n}>{formatCount(x.n_placed || x.n, lang)}</span>
                            </label>
                            {x.code === 'road_segment' && x.n_placed > 0 && on.has(x.code) && Math.round(zoom) < SECTIONS_FROM && (
                              <p className={own.lack}>{t('entityMap.zoomInRoads')}</p>
                            )}
                            {!focus && x.code === 'small_power_plant' && x.n_placed > 0 && <p className={own.lack}>{t('entityMap.plantsHint')}</p>}
                            {x.n_placed < x.n && (
                              <p className={own.lack}>
                                {x.n_placed === 0
                                  ? t('entityMap.allUnplaced')
                                  : t('entityMap.unplaced', { n: formatCount(x.n - x.n_placed, lang) })}
                              </p>
                            )}
                          </li>
                          )
                        ))}
                      </ul>
                    )}
                  </section>
                );
              })}

              <section className={css.block} aria-labelledby="networks-title">
                <h2 id="networks-title">{t('entityMap.networks')}</h2>
                {NETWORKS.map((n) => (
                  <label key={n} className={css.check}>
                    <input
                      type="checkbox"
                      checked={networks.has(n)}
                      onChange={(e) => setNetworks((o) => changed(o, [n], e.target.checked))}
                    />
                    <Sign look={{ group: '', colour: NETWORK_COLOUR[n], shape: 'circle' }} kind="line" />
                    <span className={css.srcName}>{t(`entityMap.network.${n}`)}</span>
                  </label>
                ))}
                <label className={own.flood}>
                  <span>{t('entityMap.floods')}</span>
                  <select
                    className={css.period}
                    value={flood ?? ''}
                    onChange={(e) => setFlood((e.target.value || null) as Flood | null)}
                  >
                    <option value="">{t('entityMap.flood.none')}</option>
                    {FLOODS.map((f) => (
                      <option key={f} value={f}>
                        {t(`entityMap.flood.${f}`)}
                      </option>
                    ))}
                  </select>
                </label>
                {flood && Math.round(zoom) < FLOODS_FROM && <p className={css.hint}>{t('entityMap.zoomIn')}</p>}
              </section>

              {mayWater && (
                <section className={css.block} aria-label={t('waterAreas.title')} ref={toLayer}>
                  <label className={css.check}>
                    <input
                      type="checkbox"
                      checked={waterOn}
                      onChange={(e) => {
                        go({ water: e.target.checked, entity: selected ?? undefined });
                        setWater(null);
                      }}
                    />
                    <b>{t('waterAreas.title')}</b>
                  </label>
                  {waterOn && waterAreas.isError && <p className={css.hint} role="alert">{t('waterAreas.failed')}</p>}
                  {waterOn && waterAreas.data && (
                    <WaterAreasPanel areas={waterItems} since={waterAreas.data.since} onPick={pickFromList} />
                  )}
                </section>
              )}

              {!focus && missing.length > 0 && (
                <section className={css.block} aria-labelledby="missing-title">
                  <h2 id="missing-title">{t('entityMap.missing')}</h2>
                  <p className={css.hint}>{t('entityMap.missingHint')}</p>
                  <p className={own.missing}>{missing.join(', ')}</p>
                </section>
              )}
              <Attribution credits={credits} />
            </>
          )}
        </Answer>
        )}
      </aside>

      <div className={css.mapArea}>
        <LeafletMap
          base={base.data}
          dots={NONE}
          cells={NONE}
          cellDeg={0.05}
          selected={null}
          basemap={basemap}
          dark={dark}
          onPick={pick}
          onMap={setMap}
          label={focus ? t('orgMaps.objectsOf', { name: focus.name }) : t('entityMap.title')}
          focus={focus}
        />
        <div className={css.tools}>
          <button
            type="button"
            aria-pressed={full}
            onClick={() => setFull((f) => !f)}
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
        {(areas.busy || things.busy || (waterOn && waterAreas.isLoading) || (grid && gridData.isPending)) && (
          <p className={css.wait} role="status">
            {t('state.loading')}
          </p>
        )}
      </div>

      {!grid && water && waterChoice && waterAreas.data && waterAt && (
        <WaterAreaDrawer
          choice={waterChoice}
          since={waterAreas.data.since}
          credits={waterAreas.data.attribution}
          onOpen={(a) => setWater({ ...water, open: a?.entity_id ?? null })}
          onClose={() => setWater(null)}
        />
      )}
      {other != null && (grid || !waterAt) && !(focus && selected != null && (!type || hides(type))) && <EntityDrawer key={other} id={other} nameOf={nameOf} onClose={close} onPick={pick} />}
    </div>
  );
}
