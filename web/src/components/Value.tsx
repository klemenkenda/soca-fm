// A number is never shown alone: its unit and the time it holds for come with it.
import { useTranslation } from 'react-i18next';

import { ageSeconds, formatAge, formatInstant, formatNumber } from '../format';
import { useNow } from '../hooks';
import css from './Value.module.css';

export function Value({
  label,
  value,
  unit,
  time,
  staleAfterS,
  maxDigits,
  timeLabel,
}: {
  label: string;
  value: number | null | undefined;
  /** Written as given; leave out only for a count. */
  unit?: string;
  /** The instant the value holds for. */
  time: string | number | null | undefined;
  /** Older than this many seconds, the value is marked as old. */
  staleAfterS?: number;
  maxDigits?: number;
  /** `local_day`: the value belongs to a day, which is shown without an hour and without an age in hours. */
  timeLabel?: string;
}) {
  const { t, i18n } = useTranslation();
  const now = useNow();
  const lang = i18n.language;
  const ageS = time == null ? null : ageSeconds(time, now);
  const stale = ageS != null && staleAfterS != null && ageS > staleAfterS;

  return (
    <div className={css.value} data-stale={stale || undefined}>
      <div className={css.label}>{label}</div>
      {value == null ? (
        <div className={css.none}>{t('state.noData')}</div>
      ) : (
        <div className={css.number}>
          {formatNumber(value, lang, maxDigits)}
          {unit && <span className={css.unit}> {unit}</span>}
        </div>
      )}
      {time != null && ageS != null && (
        <time className={css.time} dateTime={new Date(time).toISOString()}>
          {stale
            ? t('state.stale', { age: formatAge(ageS, lang) })
            : t('value.asOf', { time: formatInstant(time, lang, timeLabel), age: formatAge(ageS, lang) })}
        </time>
      )}
    </div>
  );
}
