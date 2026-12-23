// The property market on a dashboard (D-161): a chunk of its own, loaded by who opens it, and its words with it.
import { useEffect } from 'react';

import { Answer } from '../../components/states';
import i18n from '../../i18n';
import en from '../../i18n/locales/market/en.json';
import sl from '../../i18n/locales/market/sl.json';
import { Attribution } from '../../components/Attribution';
import type { Of } from '../spec';
import { forget, useProperty } from './data';
import { MapView } from './MapView';
import { History, Places } from './Pictures';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { market: words }, true, false);

const VIEWS = { map: MapView, years: History, places: Places };

export default function Market({ view }: { view: NonNullable<Of<'property_market'>['view']> }) {
  const query = useProperty();
  const View = VIEWS[view];
  // the next page begins with the country and the newest year again
  useEffect(() => forget, []);
  return (
    <Answer query={query} isEmpty={(p) => p.years.length === 0}>
      {(property) => (
        <>
          <View property={property} />
          <Attribution credits={property.attribution} />
        </>
      )}
    </Answer>
  );
}
