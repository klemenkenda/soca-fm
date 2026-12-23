// The electricity of Slovenia as one dashboard shows it (D-176).
import i18n from '../../i18n';
import en from '../../i18n/locales/power/en.json';
import sl from '../../i18n/locales/power/sl.json';
import type { Of } from '../spec';
import { Archive } from './Archive';
import { Today } from './Today';

// its words come with it, not with the first page of the app; the titles of the parts are with the others
for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { power: words }, true, false);

const VIEWS = { day: Today, archive: Archive };

export default function Power({ view }: { view: NonNullable<Of<'power_grid'>['view']> }) {
  const View = VIEWS[view];
  return <View />;
}
