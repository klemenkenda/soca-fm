// What happened in the last day, for the alerts page: the same incidents that the board draws (fires, accidents,
// closed roads, felt earthquakes), as a list. They are reports of others, not thresholds that a rule judged, so
// they have no level and nobody acknowledges them.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../../api/client';
import { useBoardEvents, useMapBase, useMe } from '../../api/queries';
import { formatInstant, formatNumber } from '../../format';
import { useNow } from '../../hooks';
import { Attribution } from '../Attribution';
import { GLYPHS, kindOf, SHOWN_TYPES } from '../board/marks';
import css from './Incidents.module.css';

const HOUR = 3_600_000;
const FIRST = 12;

const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v.trim() : null);

/** What the source says about it, in the reader's language where it has one. */
function saidOf(e: Schemas['Event'], lang: string): string | null {
  return text(e.attrs[lang === 'sl' ? 'text_sl' : 'text_en']) ?? text(e.attrs.subtype_name);
}

export function Incidents() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const me = useMe();
  const base = useMapBase();
  const now = useNow();
  // by the quarter of an hour, as on the board: the same question, the same answer in the cache
  const since = new Date(Math.floor((now - 24 * HOUR) / (HOUR / 4)) * (HOUR / 4)).toISOString();
  const events = useBoardEvents(SHOWN_TYPES, since);
  const [all, setAll] = useState(false);

  const nameOf = new Map((base.data?.municipalities ?? []).map((m) => [m.entity_id, m.name]));
  const items = (events.data?.items ?? []).flatMap((e) => {
    const kind = kindOf(e);
    return kind ? [{ e, kind }] : [];
  });
  return (
    <section className={css.section} aria-labelledby="incidents-title">
      <h2 id="incidents-title">
        {t('incidents.title')} {items.length > 0 && <span className={css.n}>{formatNumber(items.length, lang)}</span>}
      </h2>
      {me.data?.anonymous && <p className={css.quiet}>{t('incidents.loggedOut')}</p>}
      {events.isPending ? (
        <p className={css.quiet}>{t('state.loading')}</p>
      ) : events.isError ? (
        <p className={css.quiet}>{t('state.failed')}</p>
      ) : items.length === 0 ? (
        // to a visitor "none" would be untrue: most are only shown after login
        !me.data?.anonymous && <p className={css.quiet}>{t('incidents.none')}</p>
      ) : (
        <>
          <ul className={css.list}>
            {(all ? items : items.slice(0, FIRST)).map(({ e, kind }) => {
              const place = text(e.attrs.municipality) ?? nameOf.get(e.entity_id ?? 0);
              const name =
                kind === 'quake'
                  ? t('board.quake', { m: formatNumber(e.magnitude ?? 0, lang, 1) })
                  : t(`board.kind.${kind}`);
              const said = saidOf(e, lang);
              return (
                <li key={e.event_id}>
                  <span className={css.disc}>
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d={GLYPHS[kind]} />
                    </svg>
                  </span>
                  <span className={css.what}>
                    <b>{place ? `${place}: ${name}` : name.charAt(0).toUpperCase() + name.slice(1)}</b>
                    {said && <small>{said}</small>}
                  </span>
                  <time dateTime={e.t_start}>{formatInstant(e.t_start, lang)}</time>
                </li>
              );
            })}
          </ul>
          {!all && items.length > FIRST && (
            <button type="button" className={css.more} onClick={() => setAll(true)}>
              {t('incidents.all', { n: formatNumber(items.length, lang) })}
            </button>
          )}
          <Attribution credits={events.data.attribution} />
        </>
      )}
    </section>
  );
}
