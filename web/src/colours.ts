// What a colour means, for every page: a kind of event, the strength of an earthquake, a temperature. One place,
// so that the overview, the map, the board and the alerts say the same thing with the same colour.
// Fields of data (water, weather, air ...) have theirs in `components/catalogue/fields.ts`; levels of warnings
// (amber, red) are in tokens.css and are used for nothing else.

import type { CSSProperties } from 'react';

/** The kinds of events by the group they are counted under, and the kinds of the board. */
const EVENTS: Record<string, string> = {
  lightning: 'var(--ev-lightning)',
  intervention: 'var(--ev-intervention)',
  road_event: 'var(--ev-road)',
  traffic_accident: 'var(--ev-accident)',
  earthquake: 'var(--ev-earthquake)',
  official_warning: 'var(--ev-warning)',
  roadworks: 'var(--ev-roadworks)',
  grid_outage: 'var(--ev-outage)',
  power_cut: 'var(--ev-power-cut)',
  threshold_exceedance: 'var(--ev-threshold)',
  satellite_hotspot: 'var(--ev-hotspot)',
  satellite_heat_known: 'var(--ev-heat-known)',
  fire: 'var(--ev-fire)',
  nature: 'var(--ev-nature)',
  crash: 'var(--ev-road)',
  hazmat: 'var(--ev-hazmat)',
  rescue: 'var(--ev-rescue)',
  closure: 'var(--ev-closure)',
  quake: 'var(--ev-earthquake)',
  nuclear: 'var(--ev-nuclear)',
  // the types behind the kinds of the board, where they are counted one by one
  intervention_fire: 'var(--ev-fire)',
  intervention_natural: 'var(--ev-nature)',
  intervention_transport: 'var(--ev-road)',
  reported_accident: 'var(--ev-accident)',
  intervention_hazmat: 'var(--ev-hazmat)',
  intervention_rescue: 'var(--ev-rescue)',
  intervention_nuclear_other: 'var(--ev-nuclear)',
  congestion: 'var(--ev-roadworks)',
  weather_condition: 'var(--ev-nature)',
};
export const eventColour = (kind: string): string => EVENTS[kind] ?? 'var(--field-other)';

/** The colour of a quantity is that of its field; of the weather, rain and snow and wind have their own. */
const QUANTITIES: [RegExp, string][] = [
  [/^snow/, 'var(--snow)'],
  [/^wind_/, 'var(--wind-4)'],
  [/^precipitation|^dew_point|humidity/, 'var(--cat-1)'],
  [/^(discharge|water_|groundwater|sea_|wave_|salinity|turbidity|dissolved_oxygen|sediment|inflow)/, 'var(--field-water)'],
  [/^(pm\d|no2|nox|o3|so2|co$|co_|stack_|nh3|benzene|dust|pollen|aerosol|hcho)/, 'var(--field-air)'],
  [/^dose_rate/, 'var(--field-radiation)'],
  [/^(electric|energy|gas_|power|reactive|voltage|renewable|installed|unavailable|transfer|reserve|congestion|lamp|dimming|solar_irradiation)/, 'var(--field-energy)'],
  [/^(traffic|vehicle|travel|road_acc|road_occ|parking|parked|vacant|bicycle|bikes|docks|pedestrian|daily_traffic|active_traffic|charging)/, 'var(--field-mobility)'],
  [/temperature|sunshine|solar|cloud|air_pressure|visibility|evapo/, 'var(--field-weather)'],
  [/^(soil|nd|evi|fpar|leaf|channel|backscatter|carbon)/, 'var(--field-earth)'],
];
export const quantityColour = (code: string | null | undefined): string =>
  QUANTITIES.find(([like]) => like.test(code ?? ''))?.[1] ?? 'var(--accent)';

/** For what surrounds a chart: the chart and its bars read the colour from here. */
export const toneOf = (quantity: string | null | undefined): CSSProperties =>
  ({ '--tone': quantityColour(quantity) }) as CSSProperties;

/** Earthquakes by magnitude: each whole step is about thirty times more energy. Below 2 hardly anybody feels one,
 * from 4 on there may be damage. */
export const QUAKE_EDGES = [1, 2, 3, 4];
export const QUAKES = [1, 2, 3, 4, 5].map((i) => `var(--quake-${i})`);
export const quakeClass = (magnitude: number): number => QUAKE_EDGES.filter((e) => magnitude >= e).length;
export const quakeColour = (magnitude: number | null | undefined): string => QUAKES[quakeClass(magnitude ?? 0)]!;

/** A colour in six strengths, for counts: pale for one, full for many. */
export const shade = (colour: string, step: number): string =>
  step >= 5 ? colour : `color-mix(in srgb, ${colour} ${[28, 42, 56, 70, 85][Math.max(0, step)]}%, var(--panel-solid))`;

/** Temperatures always have the same colour, whatever else is on the map: violet and blue for frost, cool blues and
 * greens up to 12 °C, yellow for mild, orange for warm, red for hot. */
const TEMPERATURES: [number, [number, number, number]][] = [
  [-20, [76, 42, 133]],
  [-10, [52, 54, 160]],
  [-2, [32, 84, 190]],
  [1, [58, 134, 226]],
  [4, [112, 190, 240]],
  [6, [96, 206, 204]],
  [9, [74, 182, 128]],
  [12, [146, 200, 92]],
  [16, [214, 208, 92]],
  [20, [245, 184, 64]],
  [25, [239, 128, 48]],
  [30, [214, 66, 46]],
  [36, [140, 22, 50]],
];
export function temperatureColour(celsius: number): string {
  const last = TEMPERATURES.length - 1;
  const t = Math.min(TEMPERATURES[last]![0], Math.max(TEMPERATURES[0]![0], celsius));
  const i = Math.min(last - 1, TEMPERATURES.findLastIndex(([at]) => at <= t));
  const [[a, from], [b, to]] = [TEMPERATURES[i]!, TEMPERATURES[i + 1]!];
  const k = (t - a) / (b - a);
  return `#${from.map((c, j) => Math.round(c + k * (to[j]! - c)).toString(16).padStart(2, '0')).join('')}`;
}
