// Sources that have no series by design: their page says what they are, in place of "0 series, no data".
type Kind = 'events' | 'register' | 'files';

const KINDS: Record<Kind, string[]> = {
  /** things that happen, at a time and mostly at a place */
  events: ['celje_cuts', 'firms', 'meteoalarm', 'power_cuts', 'soca_rules'],
  /** a state on a day: registers, maps, grids of people */
  register: ['census_grid', 'drsv_hidro', 'gurs_kgi', 'gurs_kn', 'gurs_rn', 'gurs_rpe', 'osm', 'static', 'zgs', 'zzzs_rizddz'],
  /** forecasts as they were issued, kept to be compared (D-178) */
  files: ['icon_eu'],
};
const KIND_OF = new Map((Object.keys(KINDS) as Kind[]).flatMap((kind) => KINDS[kind].map((name) => [name, kind] as const)));

/** The kind of a source without series; `unknown` where nobody has said it here; null for a source with series. */
export function withoutSeries(source: { name: string; n_series: number }): Kind | 'unknown' | null {
  return source.n_series > 0 ? null : (KIND_OF.get(source.name) ?? 'unknown');
}
