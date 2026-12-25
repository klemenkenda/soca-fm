// The last 24 hours, hour by hour, of the feeds that come within the day. A row opens to its places.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useOpsMissingHours, useOpsMissingHoursOf } from '../../api/queries';
import { formatNumber } from '../../format';
import page from '../../pages/page.module.css';
import { Answer } from '../states';
import css from './missing.module.css';
import { Axis, Share, useSourceName } from './MissingRows';
import { LEVELS, MissingStrip } from './MissingStrip';

export function MissingHours() {
  const { t } = useTranslation();
  const hours = useOpsMissingHours();
  const nameOf = useSourceName();
  const [open, setOpen] = useState<string>();
  return (
    <Answer query={hours}>
      {(data) => {
        const short = data.rows.filter((r) => !r.complete);
        const complete = data.rows.filter((r) => r.complete);
        return (
          <>
            <p className={page.hint}>{t('opsMissing.hoursLead')}</p>
            {data.rows.length === 0 && <p>{t('opsMissing.hoursNotYet')}</p>}
            {data.rows.length > 0 && (
              <ul className={css.legend}>
                {LEVELS.map((level) => (
                  <li key={level}><i data-m={level} aria-hidden="true" />{t(`opsMissing.level.${level}`)}</li>
                ))}
              </ul>
            )}
            {data.rows.length > 0 && short.length === 0 && <p>{t('opsMissing.allWell')}</p>}
            {short.length > 0 && (
              <section className={css.card} aria-label={t('opsMissing.live')}>
                <h2>{t('opsMissing.live')}</h2>
                <Axis starts={data.starts} unit="hour" />
                {short.map((r) => {
                  const id = `${r.source}:${r.feed}`;
                  const name = nameOf(r);
                  return (
                    <div key={id}>
                      <div className={css.row}>
                        <button type="button" className={css.name} aria-expanded={open === id} onClick={() => setOpen(open === id ? undefined : id)} title={t(open === id ? 'opsMissing.close' : 'opsMissing.open', { name })}>
                          {name}
                        </button>
                        <MissingStrip starts={data.starts} cells={r.cells.map((c) => ({ ...c, silent: 0 }))} unit="hour" label={name} />
                        <Share missing={r.missing} due={r.due}>{t('opsMissing.series', { count: Math.max(...r.cells.map((c) => c.short)) })}</Share>
                      </div>
                      {open === id && <Places source={r.source} feed={r.feed} />}
                    </div>
                  );
                })}
              </section>
            )}
            {complete.length > 0 && (
              <details className={`${css.card} ${css.fold}`}>
                <summary>{t('opsMissing.complete', { count: complete.length })}</summary>
                <p>{complete.map(nameOf).join('; ')}</p>
              </details>
            )}
          </>
        );
      }}
    </Answer>
  );
}

function Places({ source, feed }: { source: string; feed: string }) {
  const { t, i18n } = useTranslation();
  const detail = useOpsMissingHoursOf(source, feed);
  return (
    <div className={css.inside}>
      <Answer query={detail}>
        {(data) => (
          <>
            <p className={css.note}>
              {data.n_places === 0 ? t('opsMissing.noPlaces')
                : data.n_places > data.places.length ? t('opsMissing.places', { shown: data.places.length, all: formatNumber(data.n_places, i18n.language, 0) })
                  : t('opsMissing.placesAll', { count: data.n_places })}
            </p>
            {data.places.map((p) => (
              <div key={p.place ?? p.name} className={css.row} data-sub>
                <span className={css.place}>{p.place == null ? p.name : <Link to={`/entities/${p.place}`}>{p.name}</Link>}</span>
                <MissingStrip starts={data.starts} cells={p.cells} unit="hour" label={p.name} single absent={(start) => (data.waiting.includes(start) ? 'wait' : 'ok')} />
                <span className={css.told}><small>{t('opsMissing.series', { count: p.series })}</small></span>
              </div>
            ))}
          </>
        )}
      </Answer>
    </div>
  );
}
