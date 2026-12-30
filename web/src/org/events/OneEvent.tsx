// One event: what, where and when, how exactly the place is known, who says so, and what else happened on that day.
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { ApiError } from '../../api/client';
import { useMapBase, type EventItem } from '../../api/queries';
import { Attribution } from '../../components/Attribution';
import { useReader } from '../../components/events/EventPhases';
import { Link } from '../../components/Link';
import { LeafletMap, type Dot } from '../../components/map/Leaflet';
import { Failed, Loading } from '../../components/states';
import { TabName } from '../../components/TabName';
import { tell } from '../../eventLine';
import { formatTime } from '../../format';
import { useTheme } from '../../hooks';
import { Head } from '../Head';
import { useFocus } from '../maps/focusOf';
import org from '../org.module.css';
import { signOf } from '../signs';
import { dayOf, isPrivate, useOne } from './data';
import css from './events.module.css';
import './words';

export function OrgEvent() {
  const { t } = useTranslation();
  const id = Number(useParams().id);
  const event = useOne(id);
  const gone = !(id > 0) || (event.error instanceof ApiError && event.error.status === 404) || (event.data && isPrivate(event.data.type));
  if (gone) return <Missing />;
  if (event.isError) return <Failed onRetry={() => void event.refetch()} />;
  if (!event.data) return <Loading />;
  return (
    <>
      <p className={css.back}><Link to="/events">{t('orgEvents.title')}</Link></p>
      <One event={event.data} credits={event.data.attribution} point={(event.data.geometry as { type?: string } | null | undefined)?.type === 'Point'} />
    </>
  ); // prettier-ignore
}

function Missing() {
  const { t } = useTranslation();
  return (
    <>
      <TabName name={t('orgEvents.title')} />
      <Head title={t('orgEvents.missing')} />
      <p className={org.quiet}>
        <Link to="/events">{t('orgEvents.back')}</Link>
      </p>
    </>
  );
}

function One({ event, credits, point }: { event: EventItem; credits: Parameters<typeof Attribution>[0]['credits']; point: boolean }) {
  const reader = useReader();
  const { t, lang } = reader;
  const { name, where, when, more } = tell(event, reader);
  const day = dayOf(event.t_start);
  const placed = point && event.lon != null && event.lat != null;
  const facts: [string, string][] = [
    [t('orgEvents.when'), when],
    [t('orgEvents.where'), where],
    [t('orgEvents.place'), t(`orgEvents.quality.${!placed ? 'none' : event.geom_quality}`)],
    [t('orgEvents.received'), formatTime(event.first_seen, lang)],
  ];
  return (
    <>
      <TabName name={name} />
      <Head title={name} />
      <div className={css.one}>
        <section className={org.card} aria-label={t('orgEvents.about')}>
          {more.length > 0 && <p>{more.join(' · ')}</p>}
          <dl>
            {facts.filter(([, v]) => v).map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <p><Link to={`/events?from=${day}&to=${day}`}>{t('orgEvents.sameDay')}</Link></p>
          <Attribution credits={credits} />
        </section>
        {placed && <Place event={event} name={name} where={where} />}
      </div>
    </>
  ); // prettier-ignore
}

function Place({ event, name, where }: { event: EventItem; name: string; where: string }) {
  const { t } = useTranslation();
  const base = useMapBase();
  const focus = useFocus();
  const [theme] = useTheme();
  const [selected] = useState(null);
  const dots = useMemo((): Dot[] => [{ id: event.event_id, lon: event.lon!, lat: event.lat!, colour: signOf(event).colour, tip: [name, where].filter(Boolean) }], [event, name, where]);
  return (
    <div className={css.map}>
      <LeafletMap inPage base={base.data} dots={dots} cells={[]} cellDeg={0.05} selected={selected} basemap="muted" dark={theme === 'dark'} onPick={() => undefined} label={t('orgEvents.map')} focus={focus} />
    </div>
  ); // prettier-ignore
}
