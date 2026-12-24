// Official live stations without a value for more than a day (D-204), also those that nothing is known to be usual of.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { type SilentStation, useOpsSilent } from '../../api/queries';
import { ageSeconds, formatDuration, formatTime } from '../../format';
import { useNow } from '../../hooks';
import { Answer } from '../states';
import css from './missing.module.css';
import { useSourceName } from './MissingRows';

const SHOWN = 10;

function Line({ row, now }: { row: SilentStation; now: number }) {
  const { t, i18n } = useTranslation();
  const nameOf = useSourceName();
  return (
    <li>
      <span>{row.place == null ? t('opsMissing.mute.all', { count: row.of }) : <Link to={`/entities/${row.place}`}>{row.name}</Link>}</span>
      <span className={css.none}>{nameOf(row)}</span>
      <span>{t('opsMissing.mute.since', { time: formatTime(row.since, i18n.language), long: formatDuration(ageSeconds(row.since, now), i18n.language) })}</span>
      <span className={css.none}>{row.why && t(`opsMissing.mute.${row.why}`)}</span>
    </li>
  );
}

export function SilentStations() {
  const { t } = useTranslation();
  const silent = useOpsSilent();
  const now = useNow(60_000);
  const list = (rows: SilentStation[]) => (
    <ul className={css.mute}>
      {rows.map((r) => <Line key={`${r.source}:${r.feed}:${r.place}`} row={r} now={now} />)}
    </ul>
  );
  return (
    <section className={css.card} aria-label={t('opsMissing.mute.title')}>
      <h2>{t('opsMissing.mute.title')}</h2>
      <Answer query={silent}>
        {({ stations }) =>
          stations.length === 0 ? <p className={css.none}>{t('opsMissing.mute.none')}</p> : (
            <>
              <p className={css.lead}>{t('opsMissing.mute.lead')}</p>
              {list(stations.slice(0, SHOWN))}
              {stations.length > SHOWN && (
                <details className={css.fold}>
                  <summary>{t('opsMissing.mute.more', { count: stations.length - SHOWN })}</summary>
                  {list(stations.slice(SHOWN))}
                </details>
              )}
            </>
          )
        }
      </Answer>
    </section>
  );
}
