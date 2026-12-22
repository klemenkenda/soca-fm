// The map of the things themselves, without any measurement: every type of entity the twin knows,
// drawn from vector tiles, with the networks and the flood zones. The panel counts each type, says
// where places are missing and which types there is nothing of yet; a click opens what is known.
import L from 'leaflet';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import type { Schemas } from '../api/client';
import { useEntity, useEntitySearch, useEntityTypes, useMapBase, useWaterNow } from '../api/queries';
import { Attribution } from '../components/Attribution';
import { EntityDrawer } from '../components/map/EntityDrawer';
import { corners, FIRST, GROUPS, lookOf, SECTIONS_FROM, type Look } from '../components/map/entityKinds';
import { glyphOf, type Glyph } from '../components/map/glyphs';
import own from '../components/map/entityMap.module.css';
import { FLOODS_FROM, floodTiles, type Flood } from '../components/map/floodZones';
import { BASEMAPS, LeafletMap, resolve, tipOf, type Basemap } from '../components/map/Leaflet';
import css from '../components/map/map.module.css';
import { useEntityLayer } from '../components/map/useEntityLayer';
import { VectorTiles } from '../components/map/vectorTiles';
import { Answer } from '../components/states';
import { formatCount, plainCode } from '../format';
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
const BASE_KEY = 'soca-objects-base';
const NETWORKS = ['roads', 'rivers'] as const;
type Network = (typeof NETWORKS)[number];
const FLOODS: Flood[] = ['Q10', 'Q100', 'Q500', 'valid'];
const NETWORK_COLOUR: Record<Network, string> = { roads: 'var(--dim)', rivers: 'var(--seq-4)' };
const NONE: never[] = [];
const WATER_PANE = 'water-today';
const LAKE_M = 11_000; // the width of the map that holds the whole of Lake Cerknica

/** A river's line by its width class: from afar thin and alike, as there are many; nearer as wide as the river. */
function riverWidth(widthClass: number, zoom: number): number {
  if (zoom < 9) return 0.4 + 0.1 * widthClass;
  if (zoom < 11) return 0.5 + 0.2 * widthClass;
  return 0.6 + 0.4 * widthClass;
}

function readOn(): Set<string> {
  try {
    const saved = localStorage.getItem(ON_KEY);
    if (saved) {
      const on = new Set(JSON.parse(saved) as string[]);
      // who switched everything off wants an empty map
      if (on.size > 0) for (const [key, types] of LATER) if (!localStorage.getItem(key)) types.forEach((x) => on.add(x));
      return on;
    }
  } catch {
    // what is saved cannot be read: start as a first visit
  }
  return new Set(FIRST);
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
        <path
          d={glyph.d}
          fill={look.colour}
          fillRule={glyph.odd ? 'evenodd' : 'nonzero'}
          transform={`translate(8 8) scale(${7.2 / glyph.half}) translate(${-glyph.x} ${-glyph.y})`}
        />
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

export function EntityMapPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [theme] = useTheme();
  const dark = theme === 'dark';
  const [params, setParams] = useSearchParams();
  const selected = params.get('entity') ? Number(params.get('entity')) : null;
  const types = useEntityTypes(lang);
  const base = useMapBase();

  const [on, setOn] = useState(readOn);
  const [networks, setNetworks] = useState<Set<Network>>(new Set());
  const [flood, setFlood] = useState<Flood | null>(null);
  const [folded, setFolded] = useState<Set<string>>(new Set(['measuring']));
  const [search, setSearch] = useState('');
  const [basemap, setBasemap] = useState<Basemap>(() => {
    const b = localStorage.getItem(BASE_KEY);
    return b && b in BASEMAPS ? (b as Basemap) : 'muted'; // a quiet ground: the colours are the objects'
  });
  useEffect(() => {
    localStorage.setItem(ON_KEY, JSON.stringify([...on]));
    for (const [key] of LATER) localStorage.setItem(key, '1');
  }, [on]);
  useEffect(() => localStorage.setItem(BASE_KEY, basemap), [basemap]);

  const byCode = useMemo(() => new Map((types.data?.items ?? []).map((x) => [x.code, x])), [types.data]);
  const nameOf = useCallback((code: string) => byCode.get(code)?.name ?? plainCode(code), [byCode]);
  const groups = useMemo(() => {
    const some = (types.data?.items ?? []).filter((x) => x.n > 0);
    return GROUPS.map((g) => {
      const place = (x: EntityType) => (g.types.includes(x.code) ? g.types.indexOf(x.code) : g.types.length);
      return {
        id: g.id,
        types: some.filter((x) => lookOf(x.code).group === g.id).sort((a, b) => place(a) - place(b)),
      };
    }).filter((g) => g.types.length > 0);
  }, [types.data]);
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
  const total = shown.reduce((n, c) => n + byCode.get(c)!.n_placed, 0);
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
  const areas = useEntityLayer(map, list(true), { dark, chosen: selected, zIndex: 3 });
  const things = useEntityLayer(map, list(false), { dark, chosen: selected, zIndex: 4 });
  const thingAt = useCallback(
    (m: L.Map, where: L.LatLng) => things.layer.current?.at(m, where) ?? areas.layer.current?.at(m, where) ?? null,
    [things.layer, areas.layer],
  );

  // the theme decides what the colours are, so the layers are made again with it
  useEffect(() => {
    if (!map) return;
    const el = map.getContainer();
    const halo = dark ? '#131e27' : '#ffffff';
    const layers: L.Layer[] = [];
    if (flood) layers.push(floodTiles(flood, el, dark));
    for (const n of NETWORKS) {
      if (!networks.has(n)) continue;
      const colour = resolve(NETWORK_COLOUR[n], el);
      const roadWidth = (cls: number) => (cls <= 2 ? 2.4 : cls <= 7 ? 1.4 : 0.8);
      layers.push(
        new VectorTiles(
          {
            url: (z, x, y) => `/api/v1/tiles/${n}/${z}/${x}/${y}.mvt`,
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
  }, [map, networks, flood, dark]);

  const pick = useCallback((id: number) => setParams({ entity: String(id) }, { replace: true }), [setParams]);
  const close = () => setParams({}, { replace: true });

  // what is under the pointer
  useEffect(() => {
    if (!map) return;
    const tip = L.tooltip({ direction: 'top', offset: [0, -8], className: css.leafTip });
    let frame = 0;
    const over = ({ latlng }: L.LeafletMouseEvent) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const found = thingAt(map, latlng);
        map.getContainer().style.cursor = found ? 'pointer' : '';
        if (!found) return void tip.remove();
        const type = String(found.props.type);
        const lines = [placeName(String(found.props.name ?? ''), t), nameOf(type)];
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
  }, [map, nameOf, pick, thingAt, t]);

  // a chosen object is brought into view, and its type is shown while it is chosen
  const entity = useEntity(selected ?? 0, lang, selected != null);
  const { lat, lon, type } = entity.data ?? {};
  const comesAndGoes = entity.data?.attrs.water_today === true;
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the type is known only once the answer is here
    if (selected != null && type) setOn((o) => (o.has(type) ? o : changed(o, [type], true)));
  }, [type, selected]);
  useEffect(() => {
    if (!map || lat == null || lon == null) return;
    // the water of such a lake is to be seen, not only where the lake is
    if (comesAndGoes) {
      map.invalidateSize(); // the panel beside the map has just opened
      map.fitBounds(L.latLng(lat, lon).toBounds(LAKE_M), { maxZoom: 13 });
    } else if (!map.getBounds().pad(-0.1).contains([lat, lon])) map.panTo([lat, lon]);
  }, [map, lat, lon, comesAndGoes]);

  // the water that is there now, over the largest extent of a lake that comes and goes
  const water = useWaterNow(selected ?? 0, selected != null && comesAndGoes);
  const outline = water.data?.outline;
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
  const found = useEntitySearch(word, lang);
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
        <h1 className={css.title}>{t('entityMap.title')}</h1>
        <p className={css.hint}>{t('entityMap.about')}</p>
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
            {found.data.items.map((e) => (
              <li key={e.entity_id}>
                <button type="button" aria-pressed={e.entity_id === selected} onClick={() => pick(e.entity_id)}>
                  <span className={css.srcName}>{placeName(e.name, t)}</span>
                  <span className={css.n}>{nameOf(e.type)}</span>
                </button>
              </li>
            ))}
            {found.data.items.length === 0 && <li className={css.hint}>{t('entityMap.notFound')}</li>}
          </ul>
        )}
        <Answer query={types}>
          {() => (
            <>
              <div className={css.actions}>
                <button type="button" onClick={() => setOn(new Set(FIRST))}>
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
                            {x.code === 'small_power_plant' && x.n_placed > 0 && <p className={own.lack}>{t('entityMap.plantsHint')}</p>}
                            {x.n_placed < x.n && (
                              <p className={own.lack}>
                                {x.n_placed === 0
                                  ? t('entityMap.allUnplaced')
                                  : t('entityMap.unplaced', { n: formatCount(x.n - x.n_placed, lang) })}
                              </p>
                            )}
                          </li>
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

              {missing.length > 0 && (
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
          label={t('entityMap.title')}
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
        {(areas.busy || things.busy) && (
          <p className={css.wait} role="status">
            {t('state.loading')}
          </p>
        )}
      </div>

      {selected != null && <EntityDrawer key={selected} id={selected} nameOf={nameOf} onClose={close} onPick={pick} />}
    </div>
  );
}
