// The document of a dashboard, as the API's schema has it, and what the editor starts a widget with.
import type { DashboardSpec, DashboardWidget } from '../api/queries';
import type { Hazard } from '../components/exposure/choice';

export const PERIODS = { '1d': 1, '7d': 7, '30d': 30, '1y': 365 } as const;
export type Period = keyof typeof PERIODS;
export const isPeriod = (text: string | null): text is Period => text != null && text in PERIODS;

export interface Filters {
  period: Period;
  quantity: string | null;
  /** The hazard an exposure dashboard starts with. */
  hazard: Hazard | null;
}

export type Kind = DashboardWidget['type'];
export type Of<T extends Kind> = Extract<DashboardWidget, { type: T }>;

/** A new widget of each kind and its size. A series of 0 or no quantity: still to be chosen. */
export const NEW: { [K in Kind]: { widget: Of<K>; w: number; h: number } } = {
  map: { widget: { type: 'map', quantity: '' }, w: 8, h: 7 },
  timeseries: { widget: { type: 'timeseries', series: 0 }, w: 8, h: 6 },
  stat: { widget: { type: 'stat', count: 'open_warnings' }, w: 4, h: 2 },
  alert_list: { widget: { type: 'alert_list', min_level: 'warning', top: 10 }, w: 4, h: 5 },
  official_warnings: { widget: { type: 'official_warnings' }, w: 4, h: 5 },
  indicator: { widget: { type: 'indicator', code: 'river_state', view: 'both', top: 10 }, w: 4, h: 5 },
  ranking: { widget: { type: 'ranking', quantity: '', order: 'highest', top: 10 }, w: 4, h: 5 },
  table: { widget: { type: 'table', source: 'events', top: 10 }, w: 4, h: 5 },
  bar: { widget: { type: 'bar', by: 'type', days: 7 }, w: 4, h: 4 },
  heat_calendar: { widget: { type: 'heat_calendar', series: 0 }, w: 12, h: 3 },
  text: { widget: { type: 'text', md_en: '', md_sl: '' }, w: 4, h: 2 },
  exposure_map: { widget: { type: 'exposure_map' }, w: 8, h: 8 },
  exposure_summary: { widget: { type: 'exposure_summary' }, w: 4, h: 8 },
  exposure_ranking: { widget: { type: 'exposure_ranking', top: 15 }, w: 5, h: 7 },
  exposure_buildings: { widget: { type: 'exposure_buildings', top: 50 }, w: 7, h: 7 },
  buoy: { widget: { type: 'buoy', view: 'scene' }, w: 12, h: 9 },
  lake: { widget: { type: 'lake', view: 'scene' }, w: 12, h: 12 },
  snow: { widget: { type: 'snow', view: 'scene' }, w: 12, h: 11 },
  river_bed: { widget: { type: 'river_bed', view: 'scene' }, w: 12, h: 12 },
  property_market: { widget: { type: 'property_market', view: 'map' }, w: 12, h: 9 },
  river_town: { widget: { type: 'river_town', view: 'scene' }, w: 12, h: 12 },
  source_arrivals: { widget: { type: 'source_arrivals', view: 'timeline' }, w: 12, h: 9 },
  training_data: { widget: { type: 'training_data', view: 'proposal' }, w: 12, h: 20 },
  radiation: { widget: { type: 'radiation', view: 'rain' }, w: 12, h: 12 },
  power_grid: { widget: { type: 'power_grid', view: 'day' }, w: 12, h: 15 },
  sun_price: { widget: { type: 'sun_price', view: 'day' }, w: 12, h: 17 },
  battery: { widget: { type: 'battery', view: 'money' }, w: 12, h: 20 },
  network_charge: { widget: { type: 'network_charge', view: 'clock' }, w: 7, h: 17 },
  burja: { widget: { type: 'burja', view: 'scene' }, w: 12, h: 15 },
  basin: { widget: { type: 'basin', view: 'scene' }, w: 12, h: 17 },
};
/** What the buoy's widget can show. */
export const BUOY_VIEWS = ['scene', 'currents', 'year', 'layers', 'rose', 'storms'] as const;
/** What the widget of Lake Cerknica can show. */
export const LAKE_VIEWS = ['scene', 'weeks', 'sameday', 'year', 'years'] as const;
/** What the widget of the natural radiation can show. */
export const RADIATION_VIEWS = ['rain', 'whatif', 'snow', 'night', 'front', 'height'] as const;
/** What the widget of the electricity can show. */
export const POWER_VIEWS = ['day', 'archive'] as const;
/** What the widget of sun, water and price can show. */
export const SUN_VIEWS = ['day', 'price', 'evening', 'imports'] as const;
/** What the widget of a battery at the grid can show. */
export const BATTERY_VIEWS = ['money', 'day', 'months', 'basis'] as const;
/** What the widget of the network charge can show. */
export const CHARGE_VIEWS = ['clock', 'household', 'claims'] as const;
/** What the widget of the burja can show. */
export const BURJA_VIEWS = ['scene', 'force', 'year'] as const;
/** What the widget of the Ljubljana basin can show. */
export const BASIN_VIEWS = ['scene', 'why', 'days'] as const;
/** What the widget of the snow at Kredarica can show. */
export const SNOW_VIEWS = ['scene', 'winter', 'winters', 'sameday', 'years'] as const;
/** What the widget of the Mura's sinking bed can show. */
export const ARRIVALS_VIEWS = ['timeline', 'table'] as const;
/** What the widget of the data for training can show. */
export const TRAINING_VIEWS = ['proposal', 'single', 'context'] as const;
export const MARKET_VIEWS = ['map', 'years', 'places'] as const;
export const TOWN_VIEWS = ['scene', 'floods', 'months'] as const;
export const BED_VIEWS = ['scene', 'years', 'periods'] as const;
export const KINDS = Object.keys(NEW) as Kind[];

export const EMPTY: DashboardSpec = { layout: [], filters: { period: '7d' }, widgets: {} };

/** Whether a widget says what it shows: one just added in the editor may not yet. */
export function isComplete(w: DashboardWidget): boolean {
  switch (w.type) {
    case 'timeseries':
    case 'heat_calendar':
      return w.series > 0;
    case 'stat':
      return !!w.count || (w.series ?? 0) > 0;
    case 'map':
    case 'ranking':
      return w.quantity !== '';
    default:
      return true;
  }
}

/** The indicators that are worked out when asked for; about.test.ts holds this to the list. */
export const INDICATORS = [
  'open_alarms', 'open_warnings', 'stations_above_threshold', 'river_state', 'aq_exceedance_days', 'feed_health',
  'data_alerts', 'silent_series', 'system_alerts', 'loader_lag', 'rows_loaded', 'disk_free',
];

/** A name for the address from a title: "Reke in jezera" -> "reke-in-jezera". */
export function slugOf(title: string): string {
  return title
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[đĐ]/g, 'd')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .slice(0, 60)
    .replace(/^-+|-+$/g, '');
}
