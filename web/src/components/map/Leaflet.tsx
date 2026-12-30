// The map page's map: background tiles, a veil over everything outside Slovenia, the places as
// dots in their field's colour, and event layers as grids, each in its own colour. Leaflet is
// driven from here; React only hands it the data.
import 'leaflet/dist/leaflet.css';

import L from 'leaflet';
import { useEffect, useRef } from 'react';

import type { MapBase } from '../../api/queries';
import { alertSvg, levelClass } from '../alerts/AlertIcon';
import type { Glyph, Shape } from '../alerts/kinds';
import { useRoadLayer } from '../roadWeather/useRoadLayer';
import type { RoadPoint } from '../roadWeather/useRoadWeather';
import { useCutLayer, type CutPoint, type CutWords } from '../cuts/useCutLayer';
import { cornersOf, lies, partsOf, type Focus } from './focus';
import css from './map.module.css';

export const BASEMAPS = {
  muted: {
    url: (dark: boolean) =>
      `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_${dark ? 'Dark' : 'Light'}_Gray_Base/MapServer/tile/{z}/{y}/{x}`,
    attribution: 'Tiles &copy; Esri, HERE, Garmin, &copy; OpenStreetMap contributors',
    maxZoom: 16,
  },
  terrain: {
    url: () => 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}',
    attribution: 'Tiles &copy; Esri, HERE, Garmin, FAO, NOAA, USGS, &copy; OpenStreetMap contributors',
    maxZoom: 18,
  },
  imagery: {
    url: () => 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attribution: 'Tiles &copy; Esri, Maxar, Earthstar Geographics',
    maxZoom: 18,
  },
  osm: {
    url: () => 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 19,
  },
} as const;
export type Basemap = keyof typeof BASEMAPS;

export interface Dot {
  id: number;
  lon: number;
  lat: number;
  colour: string;
  /** lines of the hover, the first in bold; plain text, never HTML */
  tip: string[];
  /** samples of the past and nothing of now: drawn hollow */
  hollow?: boolean;
}

/** A direction of a road counter, coloured by how its traffic moves. */
export interface TrafficDot {
  place: number;
  lon: number;
  lat: number;
  colour: string;
  /** the slower, the larger */
  radius: number;
  tip: string[];
}

export interface HeatCell {
  lon: number;
  lat: number;
  colour: string;
  /** 0 to 1 */
  strength: number;
  tip: string[];
}

/** A quantity on a grid, one step of colour a cell (`fieldOf` in fields.ts). */
export interface FieldPicture {
  bounds: [[number, number], [number, number]];
  nx: number;
  ny: number;
  /** 0: no value; else 1 to 255 along `colours` */
  steps: Uint8Array;
  colours: string[];
  say: (step: number) => string;
}

const SI = L.latLngBounds([45.42, 13.37], [46.88, 16.61]);
const WORLD: L.LatLngExpression[] = [
  [89, -179],
  [89, 179],
  [-89, 179],
  [-89, -179],
];

/** A hover from lines of text: names come from data, so they go in as text, never as HTML. */
export function tipOf(lines: string[]): HTMLElement {
  const el = document.createElement('div');
  lines.forEach((line, i) => {
    const row = document.createElement(i === 0 ? 'b' : 'div');
    row.textContent = line;
    el.appendChild(row);
  });
  return el;
}

/** A CSS colour token as the browser resolves it: Leaflet's canvas needs real colours. */
export function resolve(colour: string, el: Element): string {
  const m = /^var\((--[\w-]+)\)$/.exec(colour);
  return m ? getComputedStyle(el).getPropertyValue(m[1]!).trim() || '#888' : colour;
}

/** The dots of the places: small over the whole country, where a thousand lie side by side, larger from near. */
const dotRadius = (zoom = 8): number => Math.min(7, Math.max(3.6, 3.6 + (zoom - 8.5) * 1.1));

/** 255 steps between colours (#rrggbb), each as red, green, blue and full opacity. */
function rampOf(colours: string[]): number[][] {
  const rgb = colours.map((c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)));
  return Array.from({ length: 255 }, (_, k) => {
    const at = (k / 254) * (rgb.length - 1);
    const i = Math.min(Math.floor(at), rgb.length - 2);
    return [...rgb[i]!.map((v, j) => Math.round(v + (rgb[i + 1]![j]! - v) * (at - i))), 255];
  });
}

export function rings(geometry: { [key: string]: unknown } | null | undefined): L.LatLngExpression[][] {
  if (!geometry) return [];
  const polys =
    geometry.type === 'Polygon'
      ? [geometry.coordinates as number[][][]]
      : geometry.type === 'MultiPolygon'
        ? (geometry.coordinates as number[][][][])
        : [];
  return polys.map((p) => p[0]!.map(([x, y]) => [y!, x!] as L.LatLngTuple));
}

/** An open alert at a place, with the icon the lists show (components/alerts). */
export interface AlertMark {
  id: number;
  place: number | null;
  lon: number;
  lat: number;
  level: string;
  /** From a forecast. */
  expected?: boolean;
  shape: Shape;
  glyph: Glyph;
  tip: string[];
}

/** An area to click on, such as that of an official warning. */
export interface Area {
  ids: number[];
  geometry: { [key: string]: unknown } | null;
  colour: string;
  /** a broken edge: not begun yet */
  dashed: boolean;
  selected: boolean;
  tip: string[];
}

interface Props {
  areas?: Area[];
  onPickArea?: (ids: number[]) => void;
  base: MapBase | undefined;
  field?: FieldPicture;
  dots: Dot[];
  /** the last lies on top */
  traffic?: TrafficDot[];
  alerts?: AlertMark[];
  /** dangerous weather on the roads */
  road?: RoadPoint[];
  /** power cuts, and the words for them */
  cuts?: CutPoint[];
  cutWords?: CutWords;
  cells: HeatCell[];
  cellDeg: number;
  selected: number | null;
  basemap: Basemap;
  dark: boolean;
  /** It stands in the middle of a page that is scrolled: the wheel scrolls the page and does not zoom the map. */
  inPage?: boolean;
  onPick: (id: number) => void;
  /** the map itself, for a page that adds layers of its own; null when it is taken down */
  onMap?: (map: L.Map | null) => void;
  label: string;
  /** the area the map opens on; everything around it is pale, and nothing is drawn there. Where the map opens is read
   * once: another area is another map. */
  focus?: Focus;
}

export function LeafletMap({
  areas,
  onPickArea,
  base,
  field,
  dots,
  traffic,
  alerts,
  road,
  cuts,
  cutWords,
  cells,
  cellDeg,
  selected,
  basemap,
  dark,
  inPage = false,
  onPick,
  onMap,
  label,
  focus,
}: Props) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const tiles = useRef<L.TileLayer | null>(null);
  const veil = useRef<L.LayerGroup | null>(null);
  const dotLayer = useRef<L.LayerGroup | null>(null);
  const trafficLayer = useRef<L.LayerGroup | null>(null);
  const heatLayer = useRef<L.LayerGroup | null>(null);
  const alertLayer = useRef<L.LayerGroup | null>(null);
  const areaLayer = useRef<L.LayerGroup | null>(null);
  const within = useRef<L.PathOptions>({});
  const places = useRef<L.PathOptions>({});
  const pick = useRef(onPick);
  const tell = useRef(onMap);
  const pickArea = useRef(onPickArea);
  const wheel = useRef(!inPage);
  const home = useRef(focus ? L.latLngBounds(cornersOf(focus.box)) : SI);
  useEffect(() => {
    pick.current = onPick;
    pickArea.current = onPickArea;
  }, [onPick, onPickArea]);

  // the map itself, once
  useEffect(() => {
    if (!box.current) return;
    const m = L.map(box.current, {
      zoomSnap: 0.25,
      preferCanvas: true,
      scrollWheelZoom: wheel.current,
      maxBounds: SI.pad(0.6),
      attributionControl: true,
    });
    m.attributionControl.setPrefix(false);
    // a map without size (hidden, or in tests) cannot fit anything: it starts on the centre instead
    const start = home.current;
    const beyond = start === SI ? 1 : 3; // levels out from the start: the whole country, or the surroundings of an area
    if (box.current.clientWidth > 0) m.fitBounds(start, { padding: [12, 12] });
    else m.setView(start.getCenter(), start === SI ? 8 : 11);
    m.setMinZoom(m.getZoom() - beyond);
    m.createPane('veil').style.zIndex = '350'; // above the tiles, below the data
    m.createPane('field').style.zIndex = '360'; // above the veil, below events and places
    if (start !== SI) {
      // of an area: what is cut at its border has a pane of its own, and the places one above it, for at the border they
      // stay whole. As SVG, where only what is drawn takes the pointer
      m.createPane('within').style.zIndex = '405';
      m.createPane('places').style.zIndex = '410';
      within.current = { renderer: L.svg({ pane: 'within' }), pane: 'within' };
      places.current = { renderer: L.svg({ pane: 'places' }), pane: 'places' };
    }
    veil.current = L.layerGroup().addTo(m);
    areaLayer.current = L.layerGroup().addTo(m);
    heatLayer.current = L.layerGroup().addTo(m);
    dotLayer.current = L.layerGroup().addTo(m);
    trafficLayer.current = L.layerGroup().addTo(m);
    m.createPane('alerts').style.zIndex = '620'; // above the places, below the tooltips
    alertLayer.current = L.layerGroup().addTo(m);
    map.current = m;
    const told = tell.current;
    told?.(m);
    // while nobody has zoomed or panned, a change of size (the side panel opening) fits the country again
    let fitted = true;
    m.on('zoomstart movestart', (e) => {
      if ((e as L.LeafletEvent & { hard?: boolean }).hard !== true && userMoving) fitted = false;
    });
    let userMoving = false;
    const el = box.current;
    const mark = () => (userMoving = true);
    const unmark = () => (userMoving = false);
    el.addEventListener('pointerdown', mark);
    if (wheel.current) el.addEventListener('wheel', mark, { passive: true });
    el.addEventListener('keydown', mark);
    m.on('moveend zoomend', unmark);
    const seen =
      typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(() => {
            m.invalidateSize({ pan: false });
            if (fitted && el.clientWidth > 0) {
              m.setMinZoom(0);
              m.fitBounds(start, { padding: [12, 12], animate: false });
              m.setMinZoom(m.getZoom() - beyond);
            }
          });
    seen?.observe(box.current);
    return () => {
      el.removeEventListener('pointerdown', mark);
      el.removeEventListener('wheel', mark);
      el.removeEventListener('keydown', mark);
      seen?.disconnect();
      told?.(null);
      m.remove();
      map.current = null;
    };
  }, []);

  // background tiles
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    tiles.current?.remove();
    const b = BASEMAPS[basemap];
    tiles.current = L.tileLayer(b.url(dark), {
      attribution: b.attribution,
      maxZoom: b.maxZoom,
      // OpenStreetMap refuses tiles without a Referer; this site sends none elsewhere, so the tiles alone carry the origin
      referrerPolicy: 'strict-origin-when-cross-origin',
    } as L.TileLayerOptions).addTo(m);
  }, [basemap, dark]);

  // the veil outside the country, as in the old app: rounded bands from 10 to 70 km out, each adding
  // a little, so the country stands out and the neighbours fade away (1 - (1 - a)^n after n bands)
  useEffect(() => {
    const group = veil.current;
    if (!group || !box.current) return;
    group.clearLayers();
    const country = rings(base?.country);
    const bands = base?.bands ?? [];
    if (country.length === 0) return;
    const renderer = L.svg({ pane: 'veil' });
    const fill = dark ? '#0c141b' : '#ffffff';
    const target = dark ? 0.8 : 0.9;
    const layers = bands.length ? bands.map((b) => rings(b.geometry)) : [country];
    const alpha = 1 - (1 - target) ** (1 / layers.length);
    for (const hole of layers)
      L.polygon([WORLD, ...hole], {
        renderer,
        pane: 'veil',
        stroke: false,
        fillColor: fill,
        fillOpacity: alpha,
        interactive: false,
      }).addTo(group);
    L.polygon(country, {
      renderer,
      pane: 'veil',
      fill: false,
      color: resolve('var(--map-edge)', box.current),
      weight: 1.2,
      opacity: 0.7,
      interactive: false,
    }).addTo(group);
  }, [base, dark]);

  // the area in focus: the ground around it is pale, under the alerts and the words; the borders of the neighbours are thin
  useEffect(() => {
    const m = map.current;
    if (!m || !box.current || !focus) return;
    const pane = m.getPane('focus') ?? m.createPane('focus');
    pane.style.zIndex = '450';
    pane.style.pointerEvents = 'none';
    const renderer = L.svg({ pane: 'focus' });
    const line = { renderer, pane: 'focus', fill: false, interactive: false, color: resolve('var(--fg)', box.current) };
    const border = rings(focus.border);
    const about = partsOf(focus).flatMap(rings);
    const drawn = L.layerGroup([
      L.polygon([WORLD, ...about], {
        renderer,
        pane: 'focus',
        stroke: false,
        fillColor: dark ? '#0c141b' : '#ffffff',
        fillOpacity: 0.6,
        interactive: false,
      }),
      ...focus.neighbours.map((g) => L.polygon(rings(g).map((r) => [r]), { ...line, weight: 0.8, opacity: 0.35 })),
      L.polygon(border.map((r) => [r]), { ...line, weight: 2.4, opacity: 0.85 }),
    ]).addTo(m);
    return () => {
      drawn.remove();
      renderer.remove();
    };
  }, [focus, dark]);

  // what is not of single places (a field, the areas of warnings, the grid of events) ends at the border
  useEffect(() => {
    const m = map.current;
    if (!m || !focus) return;
    const shapes = partsOf(focus).flatMap(rings) as L.LatLngTuple[][];
    const panes = ['field', 'within'].map((name) => m.getPane(name)!);
    const cut = () => {
      const lines = shapes.map((ring) => `M${ring.map((at) => m.latLngToLayerPoint(at)).map((p) => `${p.x} ${p.y}`).join('L')}Z`);
      for (const pane of panes) {
        pane.style.clipPath = `path('${lines.join('')}')`;
        pane.style.visibility = '';
      }
    };
    // while the map zooms, the border would not fit what is drawn
    const hide = () => panes.forEach((pane) => (pane.style.visibility = 'hidden'));
    cut();
    m.on('zoomstart', hide).on('zoomend viewreset', cut);
    return () => {
      m.off('zoomstart', hide).off('zoomend viewreset', cut);
    };
  }, [focus]);

  // a quantity over the whole country: a picture stretched over its grid, and its value at the pointer
  useEffect(() => {
    const m = map.current;
    if (!m || !box.current || !field) return;
    const canvas = document.createElement('canvas');
    canvas.width = field.nx;
    canvas.height = field.ny;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const image = ctx.createImageData(field.nx, field.ny);
    const ramp = rampOf(field.colours.map((c) => resolve(c, box.current!)));
    field.steps.forEach((step, i) => {
      if (step > 0) image.data.set(ramp[step - 1]!, i * 4);
    });
    ctx.putImageData(image, 0, 0);
    const overlay = L.imageOverlay(canvas.toDataURL(), field.bounds, { pane: 'field', opacity: 0.72 }).addTo(m);
    const [[south, west], [north, east]] = field.bounds;
    const y = (lat: number) => L.CRS.EPSG3857.project(L.latLng(lat, 0)).y;
    const tip = L.tooltip({ direction: 'right', offset: [14, 0], className: css.leafTip });
    const over = ({ latlng }: L.LeafletMouseEvent) => {
      const col = Math.floor(((latlng.lng - west) / (east - west)) * field.nx);
      const row = Math.floor(((y(north) - y(latlng.lat)) / (y(north) - y(south))) * field.ny);
      const step = col >= 0 && col < field.nx && row >= 0 && row < field.ny ? field.steps[row * field.nx + col]! : 0;
      if (step === 0 || (focus && !lies(focus, { lon: latlng.lng, lat: latlng.lat }, focus.wide))) tip.remove();
      else tip.setLatLng(latlng).setContent(field.say(step)).addTo(m);
    };
    const out = () => tip.remove();
    m.on('mousemove', over).on('mouseout movestart', out);
    return () => {
      m.off('mousemove', over).off('mouseout movestart', out);
      tip.remove();
      overlay.remove();
    };
  }, [field, dark, focus]);

  // event grids
  useEffect(() => {
    const group = heatLayer.current;
    if (!group || !box.current) return;
    group.clearLayers();
    for (const c of cells) {
      L.rectangle(
        [
          [c.lat, c.lon],
          [c.lat + cellDeg, c.lon + cellDeg],
        ],
        {
          ...within.current,
          stroke: false,
          fillColor: resolve(c.colour, box.current),
          fillOpacity: 0.1 + 0.75 * c.strength,
        },
      )
        .bindTooltip(tipOf(c.tip), { sticky: true, className: css.leafTip })
        .addTo(group);
    }
  }, [cells, cellDeg]);

  // areas, under everything that has a place (on the same canvas, or that would catch their clicks)
  useEffect(() => {
    const group = areaLayer.current;
    if (!group) return;
    group.clearLayers();
    for (const a of areas ?? []) {
      L.polygon(
        rings(a.geometry).map((r) => [r]),
        {
          ...within.current,
          color: a.colour,
          weight: a.selected ? 4 : 1.8,
          dashArray: a.dashed ? '6 5' : undefined,
          fillColor: a.colour,
          fillOpacity: a.dashed ? 0.07 : 0.2,
        },
      )
        .bindTooltip(tipOf(a.tip), { sticky: true, className: css.leafTip })
        .on('click', () => pickArea.current?.(a.ids))
        .addTo(group)
        .bringToBack();
    }
  }, [areas]);

  // the places
  useEffect(() => {
    const group = dotLayer.current;
    if (!group || !box.current) return;
    group.clearLayers();
    const ring = dark ? '#131e27' : '#ffffff';
    const sel = dots.find((d) => d.id === selected);
    const small: L.CircleMarker[] = [];
    for (const d of dots) {
      if (d.id === selected) continue;
      const marker = L.circleMarker([d.lat, d.lon], {
        ...places.current,
        radius: dotRadius(map.current?.getZoom()),
        color: d.hollow ? resolve(d.colour, box.current) : ring,
        weight: d.hollow ? 1.6 : 1.2,
        fillColor: d.hollow ? ring : resolve(d.colour, box.current),
        fillOpacity: d.hollow ? 0.6 : 1,
      })
        .bindTooltip(tipOf(d.tip), { direction: 'top', offset: [0, -6], className: css.leafTip })
        .on('click', () => pick.current(d.id))
        .addTo(group);
      small.push(marker);
    }
    if (sel)
      L.circleMarker([sel.lat, sel.lon], {
        ...places.current,
        radius: 9,
        color: resolve('var(--fg)', box.current),
        weight: 2.5,
        fillColor: resolve(sel.colour, box.current),
        fillOpacity: 1,
      })
        .bindTooltip(tipOf(sel.tip), { direction: 'top', offset: [0, -10], className: css.leafTip })
        .addTo(group);
    const m = map.current;
    if (sel && m && !m.getBounds().pad(-0.1).contains([sel.lat, sel.lon])) m.panTo([sel.lat, sel.lon]);
    const resize = () => small.forEach((c) => c.setRadius(dotRadius(m?.getZoom())));
    m?.on('zoomend', resize);
    return () => {
      m?.off('zoomend', resize);
    };
  }, [dots, selected, dark]);

  // the counters on the roads; they take the place of their dots, so nothing lies over them
  useEffect(() => {
    const group = trafficLayer.current;
    if (!group || !box.current) return;
    group.clearLayers();
    for (const d of traffic ?? []) {
      L.circleMarker([d.lat, d.lon], {
        ...places.current,
        radius: d.radius,
        color: dark ? '#131e27' : '#ffffff',
        weight: 1.2,
        fillColor: resolve(d.colour, box.current),
        fillOpacity: 1,
      })
        .bindTooltip(tipOf(d.tip), { direction: 'top', offset: [0, -6], className: css.leafTip })
        .on('click', () => pick.current(d.place))
        .addTo(group)
        .bringToFront();
    }
  }, [traffic, dots, dark]);

  // the open alerts, above the places; alarms drawn last, so they lie on top
  useEffect(() => {
    const group = alertLayer.current;
    if (!group) return;
    group.clearLayers();
    for (const a of [...(alerts ?? [])].sort((x, y) => (x.level === 'alarm' ? 1 : 0) - (y.level === 'alarm' ? 1 : 0))) {
      const icon = L.divIcon({
        className: `${css.alertMark} ${levelClass(a.level, a.expected)}`,
        html: alertSvg(a.shape, a.glyph, 30),
        iconSize: [30, 30],
        iconAnchor: [15, 17],
      });
      const marker = L.marker([a.lat, a.lon], { icon, pane: 'alerts', keyboard: false }).bindTooltip(tipOf(a.tip), {
        direction: 'top',
        offset: [0, -12],
        className: css.leafTip,
      });
      if (a.place != null) marker.on('click', () => pick.current(a.place!));
      marker.addTo(group);
    }
  }, [alerts]);

  useCutLayer(map, cuts, cutWords);
  useRoadLayer(map, road);

  return <div ref={box} className={css.leaflet} role="region" aria-label={label} />;
}
