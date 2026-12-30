// Finding single events in the municipality: by kind and period, back to the first one on record, the newest first. The
// search stands in the address, so that a link can carry it: ?type=traffic_accident&from=2023-08-01&to=2023-08-31.
// How many there were over the years is on the dashboard of safety, not here.
import type { CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { useEventTypes, type EventItem } from '../../api/queries';
import { Attribution } from '../../components/Attribution';
import { useReader } from '../../components/events/EventPhases';
import { Link } from '../../components/Link';
import { Failed, Loading } from '../../components/states';
import { tell } from '../../eventLine';
import { dateFormat } from '../../format';
import { useNow } from '../../hooks';
import { useSafety } from '../boards/safety/data';
import { useOrg } from '../context';
import org from '../org.module.css';
import { signOf } from '../signs';
import { askedFor, byMonth, dayOf, isDay, KINDS, once, useFound, type Kind } from './data';
import css from './events.module.css';
import './words';

const DAY = 86_400_000;
const SPANS = [30, 365] as const;

export function OrgEvents() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { ids, slug } = useOrg();
  const today = dayOf(useNow());
  const [params, setParams] = useSearchParams();
  const known = useEventTypes(lang);
  const chosen = params.getAll('type').filter((c) => known.data?.has(c));
  const given = (key: string) => (isDay(params.get(key)) ? params.get(key)! : undefined);
  const [from, to] = [given('from'), given('to')];
  const types = known.data ? askedFor(chosen, known.data) : [];
  const withThem = types.some((c) => c.startsWith('intervention'));
  const found = useFound({ types, from, to, municipality: ids }, !!known.data);
  const report = useSafety(slug, 'own', withThem); // until when the yearly report of the interventions reaches

  const change = (next: Record<string, string[]>) => {
    const p = new URLSearchParams(params);
    for (const [key, values] of Object.entries(next)) {
      p.delete(key);
      values.forEach((v) => p.append(key, v));
    }
    setParams(p, { replace: true });
  };
  const isOn = (kind: Kind) => KINDS[kind].every((c) => chosen.includes(c));
  const kinds = Object.keys(KINDS) as Kind[];
  // chosen by a link from elsewhere, and none of the kinds here: said by name
  const others = chosen.filter((c) => !kinds.some((k) => isOn(k) && (KINDS[k] as readonly string[]).includes(c)));
  const toggle = (kind: Kind) => change({ type: isOn(kind) ? chosen.filter((c) => !(KINDS[kind] as readonly string[]).includes(c)) : [...new Set([...chosen, ...KINDS[kind]])] });
  const since = (days: number) => dayOf(Date.parse(today) - days * DAY);
  const pending = known.isPending || found.isPending || (withThem && report.isPending);
  const failed = known.isError || found.isError || (withThem && report.isError);
  const events = pending || failed ? [] : once(found.data.pages.flatMap((p) => p.items), report.data?.interventions?.until);

  return (
    <>
      <p className={org.lead}>{t('orgEvents.lead')}</p>
      <div className={css.search}>
        <div role="group" aria-label={t('orgEvents.kinds')} className={css.choice}>
          <button type="button" aria-pressed={chosen.length === 0} onClick={() => change({ type: [] })}>{t('orgEvents.all')}</button>
          {kinds.map((k) => <button key={k} type="button" aria-pressed={isOn(k)} onClick={() => toggle(k)}>{t(`orgEvents.kind.${k}`)}</button>)}
        </div>
        <div role="group" aria-label={t('orgEvents.period')} className={css.choice}>
          <button type="button" aria-pressed={!from && !to} onClick={() => change({ from: [], to: [] })}>{t('orgEvents.always')}</button>
          {SPANS.map((n) => <button key={n} type="button" aria-pressed={from === since(n) && !to} onClick={() => change({ from: [since(n)], to: [] })}>{t(`orgEvents.last${n}`)}</button>)}
          <label>{t('orgEvents.from')} <input type="date" value={from ?? ''} max={to} onChange={(e) => change({ from: isDay(e.target.value) ? [e.target.value] : [] })} /></label>
          <label>{t('orgEvents.to')} <input type="date" value={to ?? ''} min={from} onChange={(e) => change({ to: isDay(e.target.value) ? [e.target.value] : [] })} /></label>
        </div>
        {others.length > 0 && <p className={org.quiet}>{t('orgEvents.only', { names: others.map((c) => known.data?.get(c)?.name ?? c).join(', ') })}</p>}
        {chosen.length === 0 && <p className={org.quiet}>{t('orgEvents.noFlashes')}</p>}
      </div>
      {failed ? (
        <Failed onRetry={() => void Promise.all([known, found, report].filter((q) => q.isError).map((q) => q.refetch()))} />
      ) : pending ? (
        <Loading />
      ) : (
        <>
          {events.length === 0 && !found.hasNextPage && <p className={org.quiet} role="status">{t('orgEvents.none')}</p>}
          {byMonth(events).map(({ month, events: list }) => (
            <section key={month} className={css.month} aria-labelledby={`month-${month}`}>
              <h2 id={`month-${month}`}>{dateFormat(lang, { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(Date.parse(`${month}-01`))}</h2>
              <ul>{list.map((e) => <Line key={e.event_id} event={e} />)}</ul>
            </section>
          ))}
          {found.hasNextPage && (
            <button type="button" className={css.more} onClick={() => void found.fetchNextPage()} disabled={found.isFetchingNextPage}>{t('orgEvents.more')}</button>
          )}
          <p className={org.quiet}>{t('orgEvents.note')}</p>
          <Attribution credits={found.data.pages.flatMap((p) => p.attribution)} />
        </>
      )}
    </>
  ); // prettier-ignore
}

function Line({ event }: { event: EventItem }) {
  const { d, colour } = signOf(event);
  const { name, where, when, more } = tell(event, useReader());
  return (
    <li>
      <Link to={`/events/${event.event_id}`}>
        <svg viewBox="0 0 24 24" aria-hidden="true" style={{ '--tone': colour } as CSSProperties}>
          <path d={d} />
        </svg>
        <span>
          <b>{name}</b>
          {where && `: ${where}`}
          <small>{[when, ...more].join(' · ')}</small>
        </span>
      </Link>
    </li>
  );
}
