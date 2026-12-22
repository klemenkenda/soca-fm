// Which written definition (src/soca_fm/indicators/indicators.csv) stands behind the "i" of a widget. A plain
// measurement has none. tests/test_indicators.py and about.test.ts hold this to the list.
import type { DashboardWidget } from '../api/queries';

export const OF_WIDGET: Partial<Record<DashboardWidget['type'], string>> = {
  bar: 'events_counted',
  heat_calendar: 'daily_mean',
  alert_list: 'open_warnings',
  exposure_map: 'in_hazard',
  exposure_summary: 'in_hazard',
  exposure_ranking: 'in_hazard',
  exposure_buildings: 'in_hazard',
};

/** Series that somebody computes, by their key: as the column `series` of the list has them. */
export const OF_SERIES: [RegExp, string][] = [
  [/^ec:si:price_day_ahead$/, 'price_day_ahead'],
  [/^ec:si:public_power:renewable_share_of_load$/, 'renewable_share'],
  [/^ec:si:public_power:cross_border_electricity_trading$/, 'cross_border_trade'],
  [/^events:[a-z_]+:(SI|obcina:\d+):per_day$/, 'events_per_day'],
];

export const ofSeries = (key: string | undefined) => OF_SERIES.find(([is]) => key && is.test(key))?.[1];

export function indicatorOf(w: DashboardWidget): string | undefined {
  if (w.type === 'indicator') return w.code;
  if (w.type === 'stat') return w.count ?? undefined;
  return OF_WIDGET[w.type];
}
