// Some things have no name, and the import has to call them something: the waters and dams of the state
// water cadastre, the road sections of which only a number is known, the patches of land seen from space. These are descriptions, not names, so
// they are said in the page's language. A name that somebody gave stays as it is, and so does the name of a
// place in a description. The titles of alerts say the roads by the same rule: registry/road_names.py.
import type { TFunction } from 'i18next';

const GIVEN: Record<string, string> = {
  'Unnamed lake': 'lake',
  'Unnamed oxbow': 'oxbow',
  'Unnamed flooded pit': 'pit',
  'Unnamed reservoir': 'reservoir',
  'Earth dam': 'dam',
};
/** Countries, and the one price zone that is a part of a country, have English names in the registry. */
const COUNTRIES: Record<string, string> = {
  Austria: 'at',
  Croatia: 'hr',
  'European Union': 'eu',
  Hungary: 'hu',
  Italy: 'it',
  'Italy North': 'itNorth',
  Slovenia: 'si',
};
const DAM_OF = 'Dam of ';
const ROAD = /^(?:(Local road|Slip road|Motorway)|(Main road|Regional road|Slip road of) ([A-Z][A-Z0-9-]*)|([AH]\d+))(?: near (.+))?$/;
const ROADS: Record<string, string> = {
  'Local road': 'local',
  'Slip road': 'slip',
  Motorway: 'motorway',
  'Main road': 'main',
  'Regional road': 'regional',
  'Slip road of': 'slipOf',
};

/** A sensor that somebody has on the balcony: its number says nothing to a reader. */
const CITIZEN = /^(near )?(.+) \(citizen sensor \d+\)$/;

const COVERS: Record<string, string> = {
  'Alpine grassland': 'alpineGrassland',
  Arable: 'arable',
  'Bare open': 'bareOpen',
  'Built up': 'builtUp',
  'Dry open vegetated': 'dryOpen',
  'Forest broadleaf': 'broadleaf',
  'Forest conifer': 'conifer',
  'Forest mixed': 'mixed',
  Hops: 'hops',
  'Marsh meadow': 'marshMeadow',
  Meadow: 'meadow',
  'Olive grove': 'olives',
  'Orchard extensive': 'orchardExtensive',
  'Orchard intensive': 'orchardIntensive',
  'Other wetland': 'wetland',
  Overgrown: 'overgrown',
  'Peat bog': 'peatBog',
  Reed: 'reed',
  Sea: 'sea',
  Vineyard: 'vineyard',
  Water: 'water',
};
/** Patches of land whose names are not "what grows there, where". */
const PATCHES: Record<string, string> = {
  'Cerkniško jezero, lake floor': 'lakeFloor',
  'Cerkniško jezero, north': 'lakeNorth',
  'Intermittent lake near Pivka': 'lakePivka',
  'Sea, Gulf of Koper': 'gulf',
};

export function placeName(name: string, t: TFunction): string {
  if (Object.hasOwn(PATCHES, name)) return t(`entity.patch.${PATCHES[name]!}`);
  const [, near, at] = CITIZEN.exec(name) ?? [];
  if (at) return t(near ? 'entity.given.citizenNear' : 'entity.given.citizen', { place: at });
  const comma = name.indexOf(', ');
  if (comma > 0 && Object.hasOwn(COVERS, name.slice(0, comma)))
    return t('entity.cover.at', { cover: t(`entity.cover.${COVERS[name.slice(0, comma)]!}`), place: name.slice(comma + 2) });
  if (Object.hasOwn(GIVEN, name)) return t(`entity.given.${GIVEN[name]!}`);
  if (Object.hasOwn(COUNTRIES, name)) return t(`entity.countries.${COUNTRIES[name]!}`);
  if (name.startsWith(DAM_OF)) return t('entity.given.damOf', { name: placeName(name.slice(DAM_OF.length), t) });
  const [, plain, kind, code, sign, place] = ROAD.exec(name) ?? [];
  const word = plain ?? kind;
  const road = sign ?? (word && t(`entity.roads.${ROADS[word]!}`, { code }));
  if (!road) return name;
  return place ? t('entity.roads.near', { road, place }) : road;
}
