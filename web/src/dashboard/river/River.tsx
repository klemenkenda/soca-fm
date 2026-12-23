// Kostanjevica na Krki on a dashboard (D-157): a chunk of its own, loaded by who opens it, and its words with it.
import { Answer } from '../../components/states';
import i18n from '../../i18n';
import en from '../../i18n/locales/town/en.json';
import sl from '../../i18n/locales/town/sl.json';
import type { Of } from '../spec';
import { useRiver } from './data';
import { Floods, Months } from './Pictures';
import { Scene } from './Scene';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { town: words }, true, false);

const VIEWS = { scene: Scene, floods: Floods, months: Months };

export default function RiverTown({ view }: { view: NonNullable<Of<'river_town'>['view']> }) {
  const query = useRiver();
  const View = VIEWS[view];
  return (
    <Answer query={query} isEmpty={(r) => r.today < 0}>
      {(river) => <View river={river} />}
    </Answer>
  );
}
