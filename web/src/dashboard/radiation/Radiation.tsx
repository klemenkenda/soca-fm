// The natural radiation as one dashboard shows it (D-155): one kind of drawing for each effect.
import i18n from '../../i18n';
import en from '../../i18n/locales/radiation/en.json';
import sl from '../../i18n/locales/radiation/sl.json';
import type { Of } from '../spec';
import { Front } from './Front';
import { Height } from './Height';
import { Night } from './Night';
import { Rain } from './Rain';
import { Snow } from './Snow';
import { WhatIf } from './WhatIf';

// its words come with it, not with the first page of the app; the titles of the parts are with the others
for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { radiation: words }, true, false);

const VIEWS = { rain: Rain, whatif: WhatIf, snow: Snow, night: Night, front: Front, height: Height };

export default function Radiation({ view }: { view: NonNullable<Of<'radiation'>['view']> }) {
  const View = VIEWS[view];
  return <View />;
}
