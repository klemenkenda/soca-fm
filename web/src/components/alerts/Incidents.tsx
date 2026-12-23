// What happened in the last day, for the alerts page: the same incidents that the board draws (fires, accidents,
// closed roads, felt earthquakes), as a list. They are reports of others, not thresholds that a rule judged, so
// they have no level and nobody acknowledges them.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useMe } from '../../api/queries';
import { eventColour, quakeColour } from '../../colours';
import { tell } from '../../eventLine';
import { formatNumber } from '../../format';
import { Attribution } from '../Attribution';
import { GLYPHS } from '../board/marks';
import { useIncidents } from '../board/useIncidents';
import { useReader } from '../events/EventPhases';
import css from './Incidents.module.css';

const FIRST = 12;

export function Incidents() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const me = useMe();
  const reader = useReader();
  const { events, items } = useIncidents();
  const [all, setAll] = useState(false);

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
              const { name, where, when, more } = tell(e, reader);
              return (
                <li key={e.event_id}>
                  <span className={css.disc} style={{ background: kind === 'quake' ? quakeColour(e.magnitude) : eventColour(kind) }}>
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d={GLYPHS[kind]} />
                    </svg>
                  </span>
                  <span className={css.what}>
                    <b>{where ? `${name}: ${where}` : name}</b>
                    <small>{[when, ...more].join(' · ')}</small>
                  </span>
                </li>
              );
            })}
          </ul>
          {!all && items.length > FIRST && (
            <button type="button" className={css.more} onClick={() => setAll(true)}>
              {t('incidents.all', { n: formatNumber(items.length, lang) })}
            </button>
          )}
          {events.data.more && <p className={css.quiet}>{t('overview.onlyNewest', { n: formatNumber(events.data.items.length, lang) })}</p>}
          <Attribution credits={events.data.attribution} />
        </>
      )}
    </section>
  );
}
