// Which picture a dashboard gets that has none of its own: that of the field most of its widgets are about.
const FIELDS: [RegExp, string][] = [
  [/^dose_rate/, 'radioactivity'],
  [/^(discharge|water_|groundwater|sea_|wave_|salinity|turbidity|dissolved_oxygen|sediment|inflow|channel)/, 'field-water'],
  [/^(pm\d|no2|nox|o3|so2|co$|co_|stack_|nh3|benzene|dust|pollen|aerosol|hcho)/, 'field-air'],
  [/^(electric|energy|gas_|power|reactive|voltage|renewable|installed|unavailable|transfer|reserve|congestion|lamp|dimming|fuel|solar_irradiation)/, 'field-energy'],
  [/^(traffic|vehicle|travel|road_acc|road_occ|parking|parked|vacant|bicycle|bikes|docks|daily_traffic|active_traffic|charging)/, 'field-traffic'],
  [/^(emergency|intervention|injured|earthquake|lightning)/, 'field-safety'],
  [/^(pedestrian|population|flat_|house_|property|building|permit|ari_|ili_|test_|virus)/, 'field-people'],
  [/temperature|sunshine|solar|cloud|air_pressure|visibility|evapo|snow|^wind_|^precipitation|^dew_point|humidity/, 'weather'],
];

/** Where the widgets name no quantity, the group of the dashboard says what it is about. */
const GROUPS: Record<string, string> = { situation: 'field-safety', safety: 'field-safety', environment: 'field-water', infrastructure: 'field-energy' };

export function motifOf(quantities: readonly string[], category?: string | null): string {
  const count = new Map<string, number>();
  for (const code of quantities) {
    const field = FIELDS.find(([like]) => like.test(code))?.[1];
    if (field) count.set(field, (count.get(field) ?? 0) + 1);
  }
  let most: string | undefined;
  for (const [field, n] of count) if (n > (count.get(most ?? '') ?? 0)) most = field; // of equals the one nearer the top
  return most ?? GROUPS[category ?? ''] ?? 'field-system';
}
