// Beside the map: what goes on and what is announced, and below it what was before, the newest first. In so small an
// area these are few, so there is nothing to choose; further back is a click away.
import { useMemo, useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import { useEventPhase, type EventItem } from '../api/queries';
import { Attribution } from '../components/Attribution';
import { useReader } from '../components/events/EventPhases';
import { Link } from '../components/Link';
import { countedAs, fold, sumOf, tell, type Fold } from '../eventLine';
import { useNow } from '../hooks';
import { IMPORTANT, inWeek } from '../important';
import { useOrg } from './context';
import { eventPath } from './eventPath';
import css from './org.module.css';
import { useCutsGap } from './useCutsGap';
import { signOf } from './signs';

const HOUR = 3_600_000;
/** So far back at first; then three times as far with every click, to the end of what there is to look through. */
const DAYS = 30;
const FARTHEST = 3 * 365;
const WORKS = 'roadworks';
/** What comes first in the list: people in need, then roads that are shut, warnings, no electricity; works on the roads last. */
const FIRST = [/^intervention/, /accident/, /^closure/, /^(official_)?warning/, /^(power_cut|grid_outage)/];
const rankOf = (type: string): number => {
  const at = FIRST.findIndex((x) => x.test(type));
  return type.startsWith(WORKS) ? FIRST.length + 1 : at < 0 ? FIRST.length : at;
};
/** Works whose end nobody tells: a city always has a dozen of them, so they are one line. */
const endless = (e: EventItem, now: number) => e.type.startsWith(WORKS) && (!e.t_end || Date.parse(e.t_end) < now);

interface Point {
  /** an event under the pointer or in focus; null: none any more */
  onPoint: (e: EventItem | null) => void;
}

export function Happening(point: Point) {
  const { t } = useTranslation();
  const org = useOrg();
  const reader = useReader();
  const hour = Math.floor(useNow() / HOUR) * HOUR;
  const [days, setDays] = useState(DAYS);
  const [works, municipality] = useMemo(() => [[...IMPORTANT, WORKS], org.ids], [org]);
  const now = useEventPhase('now', { type: works, municipality });
  const coming = useEventPhase('coming', { type: works, municipality });
  const over = useEventPhase('over', { type: IMPORTANT, municipality, start: new Date(hour - days * 24 * HOUR).toISOString() });
  const of = (query: typeof now) => {
    const all = query.data?.pages.flatMap((p) => p.items) ?? [];
    const kept = new Set(inWeek(all));
    return all.filter((e) => kept.has(e) || e.type.startsWith(WORKS));
  };
  const going = of(now);
  const long = going.filter((e) => endless(e, hour));
  const many = long.length > 2;
  const byRank = (lines: Fold[]) => lines.sort((a, b) => rankOf(a.events[0]!.type) - rankOf(b.events[0]!.type));
  const lines = [...byRank(fold(many ? going.filter((e) => !long.includes(e)) : going, reader)), ...byRank(fold(of(coming), reader))];
  const isWork = (l: Fold) => l.events[0]!.type.startsWith(WORKS);
  const oneLine: Fold[] = many ? [{ key: WORKS, events: long, places: [], folded: true }] : [];
  const ahead = [...lines.filter((l) => !isWork(l)), ...oneLine, ...lines.filter(isWork)];
  const before = fold(of(over).sort((a, b) => Date.parse(b.t_start) - Date.parse(a.t_start)), reader);
  const older = () => {
    if (over.hasNextPage) void over.fetchNextPage();
    else setDays(Math.min(FARTHEST, days * 3));
  };
  const gap = useCutsGap(org.ids).text; // else no cut in the list would look like no cut
  const credits = [now, coming, over].flatMap((q) => q.data?.pages.flatMap((p) => p.attribution) ?? []);
  return (
    <>
      <section aria-labelledby="org-ahead">
        <h2 id="org-ahead">{t('org.happening.ahead')}</h2>
        <Lines lines={ahead} pending={now.isPending || coming.isPending} failed={now.isError || coming.isError} none={t('org.happening.noAhead')} {...point} />
        {gap && <p className={css.quiet}>{gap}</p>}
      </section>
      <section aria-labelledby="org-before">
        <h2 id="org-before">{t('org.happening.before')}</h2>
        <Lines lines={before} pending={over.isPending} failed={over.isError} none={t('org.happening.noBefore', { count: days })} {...point} />
        {(over.hasNextPage || days < FARTHEST) && !over.isPending && (
          <button type="button" className={css.older} onClick={older} disabled={over.isFetching}>
            {t('org.happening.older')}
          </button>
        )}
        <p className={css.quiet}>
          <Link to="/events">{t('org.happening.search')}</Link>
        </p>
      </section>
      <Attribution credits={credits} />
    </>
  );
}

function Lines({ lines, pending, failed, none, onPoint }: { lines: Fold[]; pending: boolean; failed: boolean; none: string } & Point) {
  const { t } = useTranslation();
  const reader = useReader();
  if (lines.length === 0) return <p className={css.quiet}>{pending ? t('state.loading') : failed ? t('org.overview.partMissing') : none}</p>;
  return (
    <ul className={css.events}>
      {lines.map((line) => {
        const first = line.events[0]!;
        const { d, colour } = signOf(first);
        const told = tell(first, reader);
        const works = line.key === WORKS;
        const roads = works ? [...new Set(line.events.map((e) => tell(e, reader).where).filter(Boolean))] : [];
        const where = line.places.length > 1 ? line.places.join(', ') : told.where;
        return (
          <li key={`${line.key}-${first.event_id}`}>
            <Link to={eventPath(line.folded ? line.events : [first])} onPointerEnter={() => onPoint(first)} onPointerLeave={() => onPoint(null)} onFocus={() => onPoint(first)} onBlur={() => onPoint(null)}>
              <svg viewBox="0 0 24 24" aria-hidden="true" style={{ '--tone': colour } as CSSProperties}>
                <path d={d} />
              </svg>
              <span>
                {works ? <b>{t('org.happening.works', { n: line.events.length })}</b> : line.folded ? <b>{t(`eventLine.${countedAs(first, reader.now)}`, { count: line.events.length })}</b> : <b>{told.name}</b>}
                {!line.folded && where && `: ${where}`}
                <small>{works ? roads.slice(0, 3).join(' · ') + (roads.length > 3 ? ` +${roads.length - 3}` : '') : line.folded ? sumOf(line.events, reader) : [told.when, ...told.more].join(' · ')}</small>
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
