// Events in the order people need them: what goes on now, what comes, the nearest first, and what is over. The API
// decides which phase an event is in, so that the pages of each list fit together.
import { useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import { useEventPhase, useMapBase, type EventFilter } from '../../api/queries';
import { eventColour, quakeColour } from '../../colours';
import { countedAs, dayWord, fold, sumOf, tell, type Fold, type Phase, type Reader } from '../../eventLine';
import { useNow } from '../../hooks';
import { Attribution } from '../Attribution';
import { useEventNames } from '../overview/eventNames';
import css from './events.module.css';

const PHASES: Phase[] = ['now', 'coming', 'over'];

/** What the line of an event needs to know of the page: the language, the time, the names of types and municipalities. */
export function useReader(): Reader & { groupOf: (type: string) => string } {
  const { t, i18n } = useTranslation();
  const base = useMapBase();
  const { nameOf, groupOf } = useEventNames(i18n.language);
  const municipality = (id: number) => base.data?.municipalities.find((m) => m.entity_id === id)?.name;
  return { t, lang: i18n.language, now: useNow(), nameOf, groupOf, municipality };
}

export function EventPhases({ rows, filter = {} }: { rows: Record<Phase, number>; filter?: EventFilter }) {
  // what comes has no beginning in the past to be asked from; what goes on may have begun long ago
  const ahead = { ...filter, start: undefined };
  const now = useEventPhase('now', ahead);
  const coming = useEventPhase('coming', ahead);
  const over = useEventPhase('over', filter);
  const queries = { now, coming, over };
  return (
    <>
      {PHASES.map((phase) => (
        <Part key={phase} phase={phase} rows={rows[phase]} query={queries[phase]} />
      ))}
      <Attribution credits={PHASES.flatMap((phase) => queries[phase].data?.pages.flatMap((p) => p.attribution) ?? [])} />
    </>
  );
}

function Part({ phase, rows, query }: { phase: Phase; rows: number; query: ReturnType<typeof useEventPhase> }) {
  const reader = useReader();
  const { t } = reader;
  const [shown, setShown] = useState(rows);
  const pages = query.data?.pages ?? [];
  const lines = fold(pages.flatMap((p) => p.items), reader);
  const more = () => {
    setShown(shown + 20);
    if (query.hasNextPage && lines.length < shown + 20) void query.fetchNextPage();
  };
  return (
    <section className={css.part}>
      <h3 className={css.phase}>{t(`eventLine.phase.${phase}`)}</h3>
      {query.isPending ? (
        <p className={css.quiet}>{t('state.loading')}</p>
      ) : query.isError ? (
        <p className={css.quiet}>{t('state.failed')}</p>
      ) : lines.length === 0 ? (
        <p className={css.quiet}>{t(`eventLine.none.${phase}`)}</p>
      ) : (
        <ul className={css.list}>
          {lines.slice(0, shown).map((line) => (
            <Line key={line.key} line={line} reader={reader} />
          ))}
        </ul>
      )}
      {(lines.length > shown || query.hasNextPage) && (
        <button type="button" className={css.more} onClick={more} disabled={query.isFetchingNextPage}>
          {t('eventLine.more')}
        </button>
      )}
    </section>
  );
}

function Line({ line, reader }: { line: Fold; reader: ReturnType<typeof useReader> }) {
  const { t, lang, now, groupOf } = reader;
  const first = line.events[0]!;
  const tone = first.type === 'earthquake' ? quakeColour(first.magnitude) : eventColour(groupOf(first.type));
  const style = { '--tone': tone } as CSSProperties;
  if (line.folded) {
    const who = typeof first.attrs.distributor === 'string' ? first.attrs.distributor : '';
    const head = [t(`eventLine.${countedAs(first, now)}`, { count: line.events.length }), who, dayWord(Date.parse(first.t_start), now, lang)];
    return (
      <li style={style}>
        <details>
          <summary>
            {head.filter(Boolean).join(', ')}
            <small>{sumOf(line.events, reader)}</small>
          </summary>
          <ul className={css.inner}>
            {line.events.map((e) => {
              const { where, when, more } = tell(e, reader);
              return (
                <li key={e.event_id}>
                  <span>{where || when}</span>
                  <small>{[where && when, ...more.filter((m) => m !== who)].filter(Boolean).join(' · ')}</small>
                </li>
              );
            })}
          </ul>
        </details>
      </li>
    );
  }
  const told = tell(first, reader);
  const where = line.places.length > 1 ? line.places.join(', ') : told.where;
  return (
    <li style={style}>
      <span>
        <b>{told.name}</b>
        {where && `: ${where}`}
      </span>
      <small>{[told.when, ...told.more].join(' · ')}</small>
    </li>
  );
}
