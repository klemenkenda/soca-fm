// The time blocks of the network charge on a dashboard (D-191): a chunk of its own, and its words with it.
import i18n from '../../i18n';
import en from '../../i18n/locales/charge/en.json';
import sl from '../../i18n/locales/charge/sl.json';
import type { Of } from '../spec';
import { Claims } from './Claims';
import { Clock } from './Clock';
import { Household } from './Household';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { networkCharge: words }, true, false);

const VIEWS = { clock: Clock, household: Household, claims: Claims };

export default function Charge({ view }: { view: NonNullable<Of<'network_charge'>['view']> }) {
  const View = VIEWS[view];
  return <View />;
}
