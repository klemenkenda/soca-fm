// The Ljubljana basin under a temperature inversion, as one dashboard shows it (D-189).
import i18n from '../../i18n';
import en from '../../i18n/locales/basin/en.json';
import sl from '../../i18n/locales/basin/sl.json';
import type { Of } from '../spec';
import { Days } from './Days';
import { Scene } from './Scene';
import { Why } from './Why';

// its words come with it, not with the first page of the app; the titles of the parts are with the others
for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { basin: words }, true, false);

const VIEWS = { scene: Scene, why: Why, days: Days };

export default function Basin({ view }: { view: NonNullable<Of<'basin'>['view']> }) {
  const View = VIEWS[view];
  return <View />;
}
