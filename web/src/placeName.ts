// The import of the state water cadastre has to call every lake, reservoir and dam something, and
// does so in English. These are descriptions, not names, so they are said in the page's language.
import type { TFunction } from 'i18next';

const GIVEN: Record<string, string> = {
  'Unnamed lake': 'lake',
  'Unnamed oxbow': 'oxbow',
  'Unnamed flooded pit': 'pit',
  'Unnamed reservoir': 'reservoir',
  'Earth dam': 'dam',
};
const DAM_OF = 'Dam of ';

export function placeName(name: string, t: TFunction): string {
  if (Object.hasOwn(GIVEN, name)) return t(`entity.given.${GIVEN[name]!}`);
  if (name.startsWith(DAM_OF)) return t('entity.given.damOf', { name: placeName(name.slice(DAM_OF.length), t) });
  return name;
}
