// The burja at Podnanos as one dashboard shows it (D-150).
import i18n from '../../i18n';
import en from '../../i18n/locales/burja/en.json';
import sl from '../../i18n/locales/burja/sl.json';
import type { Of } from '../spec';
import { Force } from './Force';
import { Scene } from './Scene';
import { Year } from './Year';

// its words come with it, not with the first page of the app; the titles of the parts are with the others
for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { burja: words }, true, false);

const VIEWS = { scene: Scene, force: Force, year: Year };

export default function Burja({ view }: { view: NonNullable<Of<'burja'>['view']> }) {
  const View = VIEWS[view];
  return <View />;
}
