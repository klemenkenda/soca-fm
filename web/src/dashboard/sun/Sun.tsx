// Sun, water and the price of electricity on a dashboard (D-156): a chunk of its own, and its words with it.
import i18n from '../../i18n';
import en from '../../i18n/locales/sun/en.json';
import sl from '../../i18n/locales/sun/sl.json';
import type { Of } from '../spec';
import { Changes } from './Changes';
import { Scene } from './Scene';
import { Evenings, Prices } from './Summers';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { sunPrice: words }, true, false);

const VIEWS = { day: Scene, price: Prices, evening: Evenings, imports: Changes };

export default function Sun({ view }: { view: NonNullable<Of<'sun_price'>['view']> }) {
  const View = VIEWS[view];
  return <View />;
}
