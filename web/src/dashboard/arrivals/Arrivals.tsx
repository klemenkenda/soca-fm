// When the sources of data came (D-174): a chunk of its own, loaded by who opens it, and its words with it.
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Answer } from '../../components/states';
import i18n from '../../i18n';
import en from '../../i18n/locales/arrivals/en.json';
import sl from '../../i18n/locales/arrivals/sl.json';
import type { Of } from '../spec';
import { useArrivals } from './data';
import { Table } from './Table';
import { Timeline } from './Timeline';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { arrivals: words }, true, false);

export default function Arrivals({ view }: { view: NonNullable<Of<'source_arrivals'>['view']> }) {
  const { i18n: used } = useTranslation();
  const query = useArrivals(used.language);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(tick);
  }, []);
  const View = view === 'table' ? Table : Timeline;
  return (
    <Answer query={query} isEmpty={(d) => d.items.length === 0}>
      {(data) => <View items={data.items} now={now} />}
    </Answer>
  );
}
