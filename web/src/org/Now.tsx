// The top of the first page, as on "Slovenia now": the map, beside it the events as a list, and below them the week by
// hour. An event of the list is shown on the map when it is pointed at, and opened there with a click.
import { lazy, Suspense, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useEventsBetween, type EventItem } from '../api/queries';
import { Attribution } from '../components/Attribution';
import { Activity } from '../components/overview/Activity';
import { useEventNames } from '../components/overview/eventNames';
import { Loading } from '../components/states';
import { formatNumber } from '../format';
import { useNow, useWidth } from '../hooks';
import { groupOfImportant, IMPORTANT, inWeek } from '../important';
import { useOrg } from './context';
import { Happening } from './Happening';
import css from './org.module.css';
import { UnplacedHere } from './Unplaced';

const NowMap = lazy(() => import('./maps/NowMap').then((m) => ({ default: m.NowMap })));

const HOUR = 3_600_000;
const DAYS = 7;
const ALL = [{ types: IMPORTANT }];

export function Now() {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const now = useNow();
  const [box, width] = useWidth();
  const { nameOf } = useEventNames(i18n.language);
  const [pointed, setPointed] = useState<EventItem | null>(null);
  const hour = Math.floor(now / HOUR) * HOUR;
  const [start, end] = [new Date(hour - (DAYS * 24 - 1) * HOUR).toISOString(), new Date(hour + HOUR).toISOString()];
  const found = useEventsBetween(ALL, start, end, org.ids);
  // every earthquake, as the country's week has them
  const week = useMemo(() => inWeek(found.items), [found.items]);
  const summary = useMemo(
    () => ({
      start,
      end,
      by_hour: week
        .filter((e) => Date.parse(e.t_start) < Date.parse(end))
        .map((e) => ({ type: e.type, hour: new Date(Math.floor(Date.parse(e.t_start) / HOUR) * HOUR).toISOString(), n: 1, magnitude: e.magnitude ?? null })),
    }),
    [week, start, end],
  );
  // here an earthquake is rare: how strong it was is said beside it, not in a key of all the colours
  const strongest = Math.max(-Infinity, ...week.flatMap((e) => (e.type === 'earthquake' && e.magnitude != null ? [e.magnitude] : [])));
  const named = (group: string) => (group === 'earthquake' && strongest > -Infinity ? t('org.now.quake', { name: nameOf(group), m: formatNumber(strongest, i18n.language, 1) }) : nameOf(group));
  const title = t('org.now.hours', { count: DAYS });
  return (
    <>
      <div className={css.top} data-map={org.modules.includes('map') || undefined}>
        {org.modules.includes('map') && (
          <section aria-label={t('org.nav.map')}>
            <Suspense fallback={<Loading />}>
              <NowMap events={week} pointed={pointed} />
            </Suspense>
            <UnplacedHere />
          </section>
        )}
        <div className={css.happening}>
          <Happening onPoint={setPointed} />
        </div>
      </div>
      <section className={css.card} aria-labelledby="org-hours-title">
        <h2 id="org-hours-title">{title}</h2>
        <div ref={box}>
          {found.isPending ? (
            <p className={css.quiet}>{t('state.loading')}</p>
          ) : found.isError ? (
            <p className={css.quiet}>{t('org.overview.partMissing')}</p>
          ) : (
            <Activity summary={summary} groupOf={(type) => groupOfImportant(type) ?? type} nameOf={named} width={width} label={title} />
          )}
        </div>
        <Attribution credits={found.attribution} />
      </section>
    </>
  );
}
