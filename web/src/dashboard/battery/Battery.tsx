// What a battery at the grid earns, on a dashboard (D-200): a chunk of its own, and its words with it.
import i18n from '../../i18n';
import en from '../../i18n/locales/battery/en.json';
import sl from '../../i18n/locales/battery/sl.json';
import type { Of } from '../spec';
import { Basis } from './Basis';
import { DayOf } from './DayOf';
import { Money } from './Money';
import { Months } from './Months';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { gridBattery: words }, true, false);

const VIEWS = { money: Money, day: DayOf, months: Months, basis: Basis };

export default function Battery({ view }: { view: NonNullable<Of<'battery'>['view']> }) {
  const View = VIEWS[view];
  return <View />;
}
