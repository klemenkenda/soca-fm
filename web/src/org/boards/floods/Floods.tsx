// "Will the river flood us, and when?": the gauges from the upper reaches to the lowest one in the municipality.
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import { Answer } from '../../../components/states';
import { useNow as useClock } from '../../../hooks';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { Rain, Wells } from './Around';
import { Beside } from './Beside';
import { apartOf, ownOf, reachesOf, useFlows, usePlaces, useTravel, type GaugeThere, type Pair } from './data';
import { Past } from './Past';
import { Apart, Scheme } from './Scheme';
import { Waves } from './Waves';
import { Zones } from './Zones';
import css from './floods.module.css';
import './words';

const NONE: GaugeThere[] = [];

export function Floods() {
  const travel = useTravel(useOrg().municipality.entity_id);
  return (
    <Answer query={travel} isEmpty={(d) => d.items.length + (d.gauges ?? []).length === 0}>
      {(d) => <Rivers pairs={d.items} there={d.gauges ?? NONE} credits={d.attribution} />}
    </Answer>
  );
}

function Rivers({ pairs, there, credits }: { pairs: Pair[]; there: GaugeThere[]; credits: Parameters<typeof Attribution>[0]['credits'] }) {
  const { t, i18n } = useTranslation();
  const now = useClock(60_000);
  const { neighbours } = useOrg();
  const linked = useMemo(() => reachesOf(pairs), [pairs]);
  const apart = useMemo(() => apartOf(pairs, there), [pairs, there]);
  const reaches = useMemo(() => [...linked, ...apart.map((g) => ({ gauges: [g], between: [], on: null }))], [linked, apart]);
  const gauges = useMemo(() => reaches.flatMap((r) => r.gauges), [reaches]);
  const places = usePlaces(gauges);
  const flows = useFlows(gauges, i18n.language);
  const own = useMemo(() => ownOf(pairs, there), [pairs, there]);
  // one that stands above the municipality on the same river is on the page already
  const around = useTravel(...neighbours.map((n) => n.entity_id)).data?.gauges ?? NONE;
  const beside = around.filter((g) => !gauges.some((x) => x.entity_id === g.entity_id));
  return (
    <div className={css.page}>
      <section className={org.card} aria-label={t('floods.scheme.title')}>
        <h2>{t('floods.scheme.title')}</h2>
        {linked.length > 0 && <Scheme reaches={linked} places={places} flows={flows.of} now={now} />}
        {apart.length > 0 && <Apart gauges={apart} flows={flows.of} now={now} />}
        {linked.length > 0 && <p className={org.quiet}>{t('floods.scheme.note')}</p>}
        {apart.length > 0 && <p className={org.quiet}>{t('floods.scheme.apart')}</p>}
        <Attribution credits={credits} />
      </section>
      <section className={org.card} aria-label={t('floods.waves.title')}>
        <h2>{t('floods.waves.title')}</h2>
        <p className={css.lead}>{t(linked.length > 0 ? 'floods.waves.lead' : 'floods.waves.leadApart')}</p>
        <Waves reaches={reaches} flows={flows.of} now={now} />
        {flows.isError && <p className={org.quiet} role="alert">{t('floods.waves.missing')}</p>}
        <p className={org.quiet}>{t('floods.waves.note')}</p>
      </section>
      <Beside gauges={beside} now={now} />
      <div className={org.cards}>
        <Rain now={now} />
        <Wells />
      </div>
      <Zones gauges={own} places={places} />
      {/* the last one is shown first: the lowest, where that is known */}
      <Past gauges={[...apart, ...linked.flatMap((r) => r.gauges)]} places={places} />
    </div>
  ); // prettier-ignore
}
