// The families of fields, each with its fixed colour (tokens.css, --field-*). The colour follows the
// family, never its rank, and every coloured mark carries its name in text beside it.
export const FAMILIES = [
  'water',
  'weather',
  'air',
  'radiation',
  'energy',
  'mobility',
  'earth',
  'society',
  'other',
] as const;
export type Family = (typeof FAMILIES)[number];

const OF: Record<string, Family> = {
  hydro: 'water',
  marine: 'water',
  meteo: 'weather',
  weather: 'weather',
  nwp: 'weather',
  climate: 'weather',
  aq: 'air',
  environment: 'radiation', // the domain holds only the radiation early-warning network
  energy: 'energy',
  mobility: 'mobility',
  traffic: 'mobility',
  safety: 'mobility',
  earth_observation: 'earth',
  satellite: 'earth',
  geo: 'earth',
  socio: 'society',
  calendar: 'society',
  mixed: 'society',
};

export const familyOf = (domain: string | undefined | null): Family => (domain ? (OF[domain] ?? 'other') : 'other');
export const colourOf = (family: Family): string => `var(--field-${family})`;
