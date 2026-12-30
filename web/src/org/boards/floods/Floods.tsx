// "Will the river flood us, and when?": the gauges from the upper reaches to the lowest one in the municipality.
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import { Answer } from '../../../components/states';
import { useNow as useClock } from '../../../hooks';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { Rain, Wells } from './Around';
import { reachesOf, useFlows, usePlaces, useTravel, type Pair } from './data';
import { Past } from './Past';
import { Scheme } from './Scheme';
import { Waves } from './Waves';
import { Zones } from './Zones';
import css from './floods.module.css';
import './words';

export function Floods() {
  const travel = useTravel(useOrg().municipality.entity_id);
  return (
    <Answer query={travel} isEmpty={(d) => d.items.length === 0}>
      {(d) => <Rivers pairs={d.items} credits={d.attribution} />}
    </Answer>
  );
}

function Rivers({ pairs, credits }: { pairs: Pair[]; credits: Parameters<typeof Attribution>[0]['credits'] }) {
  const { t, i18n } = useTranslation();
  const now = useClock(60_000);
  const reaches = useMemo(() => reachesOf(pairs), [pairs]);
  const gauges = useMemo(() => reaches.flatMap((r) => r.gauges), [reaches]);
  const places = usePlaces(gauges);
  const flows = useFlows(gauges, i18n.language);
  // those in the municipality are the lower ends of the pairs
  const own = useMemo(() => gauges.filter((g) => pairs.some((p) => p.to_gauge.entity_id === g.entity_id)), [gauges, pairs]);
  return (
    <div className={css.page}>
      <section className={org.card} aria-label={t('floods.scheme.title')}>
        <h2>{t('floods.scheme.title')}</h2>
        <Scheme reaches={reaches} places={places} flows={flows.of} now={now} />
        <p className={org.quiet}>{t('floods.scheme.note')}</p>
        <Attribution credits={credits} />
      </section>
      <section className={org.card} aria-label={t('floods.waves.title')}>
        <h2>{t('floods.waves.title')}</h2>
        <p className={css.lead}>{t('floods.waves.lead')}</p>
        <Waves reaches={reaches} flows={flows.of} now={now} />
        {flows.isError && <p className={org.quiet} role="alert">{t('floods.waves.missing')}</p>}
        <p className={org.quiet}>{t('floods.waves.note')}</p>
      </section>
      <div className={org.cards}>
        <Rain now={now} />
        <Wells />
      </div>
      <Zones gauges={own} places={places} />
      <Past gauges={gauges} places={places} />
    </div>
  ); // prettier-ignore
}
