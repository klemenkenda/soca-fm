// How each type of entity looks on the map of objects: the colour is its group's (the police have their own,
// or they would drown among nine hundred fire stations, and the lakes, or they would be taken for dams), the shape its own within the group. A type the registry adds later falls into the last group until it is named here.
export type Shape = 'circle' | 'square' | 'triangle' | 'diamond' | 'down' | 'cross' | 'hexagon' | 'ring';

export interface Look {
  group: string;
  /** CSS colour, a token of the theme */
  colour: string;
  shape: Shape;
  /** a broken line, for lines and edges of areas */
  dash?: number[];
  /** from afar, where a symbol would be too small: lying flat, not a round dot */
  flat?: boolean;
}

/** Groups in their order in the panel; the types of a group in the order of their shapes. */
export const GROUPS: { id: string; colour: string; types: string[] }[] = [
  {
    id: 'rescue',
    colour: 'var(--cat-8)',
    types: ['fire_station', 'police_station', 'civil_protection_unit', 'shelter', 'siren'],
  },
  { id: 'health', colour: 'var(--cat-5)', types: ['hospital', 'health_centre', 'pharmacy', 'care_home'] },
  {
    id: 'energy',
    colour: 'var(--cat-4)',
    types: ['power_plant', 'substation', 'gas_point', 'fuel_depot', 'power_line', 'gas_pipeline', 'supply_area', 'small_power_plant'],
  },
  {
    id: 'water',
    colour: 'var(--cat-1)',
    types: [
      'dam',
      'wastewater_plant',
      'water_source',
      'water_treatment',
      'reservoir',
      'watercourse',
      'river_reach',
      'water_body',
      'catchment',
      'flood_defence',
    ],
  },
  {
    id: 'transport',
    colour: 'var(--cat-7)',
    types: [
      'bridge',
      'tunnel',
      'airport',
      'port',
      'fuel_station',
      'charging_site',
      'car_park',
      'border_crossing',
      'railway_station',
      'road_junction',
      'road_segment',
      'railway_segment',
      'bike_station',
      'airfield',
    ],
  },
  { id: 'public', colour: 'var(--cat-3)', types: ['school', 'kindergarten', 'public_building', 'telecom_site'] },
  {
    id: 'areas',
    colour: 'var(--cat-6)',
    types: ['settlement', 'municipality', 'admin_unit', 'statistical_region', 'drinking_water_area', 'country', 'bidding_zone'],
  },
  {
    id: 'measuring',
    colour: 'var(--field-other)',
    types: ['monitoring_station', 'traffic_counter', 'grid_point', 'land_patch', 'smart_meter', 'street_light'],
  },
];
export const LAST_GROUP = 'measuring';

const SHAPES: Shape[] = ['circle', 'square', 'triangle', 'diamond', 'down', 'cross', 'hexagon', 'ring'];
const DASHES: Record<string, number[]> = {
  gas_pipeline: [7, 4],
  supply_area: [6, 4], // delimited as a catchment is: both are areas that something serves
  catchment: [6, 4],
  municipality: [8, 3],
  admin_unit: [3, 3],
  statistical_region: [12, 4],
};
const OWN_COLOUR: Record<string, string> = { police_station: 'var(--obj-police)', water_body: 'var(--obj-lake)' };
const FLAT = new Set(['water_body']);
/** Zoom of the map from which every road section is drawn; from further only the greater roads. */
export const SECTIONS_FROM = 12;

/** What a visitor sees first: the places that matter in an emergency, and the lakes, by which one finds one's way. */
export const FIRST = [
  'fire_station',
  'police_station',
  'hospital',
  'health_centre',
  'power_plant',
  'small_power_plant',
  'substation',
  'dam',
  'airport',
  'airfield',
  'water_body',
];

const looks = new Map<string, Look>(
  GROUPS.flatMap((g) =>
    g.types.map((type, i): [string, Look] => [
      type,
      { group: g.id, colour: OWN_COLOUR[type] ?? g.colour, shape: SHAPES[i % SHAPES.length]!, dash: DASHES[type], flat: FLAT.has(type) },
    ]),
  ),
);
export function lookOf(type: string): Look {
  return looks.get(type) ?? { group: LAST_GROUP, colour: 'var(--field-other)', shape: 'circle' };
}

/** The outline of a shape around a centre, as corners; a circle or a ring has none. */
export function corners(shape: Shape, x: number, y: number, r: number): [number, number][] | null {
  const at = (n: number, turn: number, k = 1): [number, number][] =>
    Array.from({ length: n }, (_, i) => {
      const a = turn + (i * 2 * Math.PI) / n;
      return [x + k * r * Math.cos(a), y + k * r * Math.sin(a)];
    });
  switch (shape) {
    case 'square':
      return at(4, Math.PI / 4, 1.2);
    case 'triangle':
      return at(3, -Math.PI / 2, 1.3);
    case 'down':
      return at(3, Math.PI / 2, 1.3);
    case 'diamond':
      return at(4, 0, 1.25);
    case 'hexagon':
      return at(6, 0, 1.15);
    case 'cross': {
      const a = 0.42 * r;
      const b = 1.15 * r;
      return (
        [[-a, -b], [a, -b], [a, -a], [b, -a], [b, a], [a, a], [a, b], [-a, b], [-a, a], [-b, a], [-b, -a], [-a, -a]] as const
      ).map(([dx, dy]) => [x + dx, y + dy]);
    }
    default:
      return null;
  }
}
