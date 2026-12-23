// The Mura's sinking bed on a dashboard (D-160): a chunk of its own, loaded by who opens it, and its words with it.
import { Answer } from '../../components/states';
import i18n from '../../i18n';
import en from '../../i18n/locales/bed/en.json';
import sl from '../../i18n/locales/bed/sl.json';
import type { Of } from '../spec';
import { useMura } from './data';
import { Periods, Years } from './Pictures';
import { Scene } from './Scene';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { bed: words }, true, false);

const VIEWS = { scene: Scene, years: Years, periods: Periods };

export default function RiverBed({ view }: { view: NonNullable<Of<'river_bed'>['view']> }) {
  const query = useMura();
  const View = VIEWS[view];
  return <Answer query={query}>{(mura) => <View mura={mura} />}</Answer>;
}
