// A number is never shown alone: its unit and the time it holds for come with it.
import { useTranslation } from 'react-i18next';

import { ageSeconds, formatAge, formatCompact, formatEnd, formatInstant, formatNumber, formatShown, shownUnit } from '../format';
import { useNow } from '../hooks';
import { told } from './remarks';
import css from './Value.module.css';

export function Value({
  label,
  value,
  unit: stored,
  time,
  staleAfterS,
  maxDigits,
  compact = false,
  timeLabel,
  of,
  remark,
  sample,
  lastTime,
}: {
  label: string;
  value: number | null | undefined;
  /** Written as given, but the wind (m/s) is shown in km/h; leave out only for a count. */
  unit?: string;
  /** The instant the value holds for. */
  time: string | number | null | undefined;
  /** Older than this many seconds, the value is marked as old. */
  staleAfterS?: number;
  maxDigits?: number;
  /** Large counts in few characters (902.9 million); the exact number stays in the title. */
  compact?: boolean;
  /** `local_day`: the value belongs to a day, which is shown without an hour and without an age in hours. */
  timeLabel?: string;
  /** The whole this count is a part of; shown only when it is more than the value. */
  of?: number | null;
  /** The value is a limit and no measurement: it is written in words. */
  remark?: string | null;
  /** The value is of a sample taken now and then: said with its time. */
  sample?: boolean;
  /** Where there is no current value: the last instant there are data for. */
  lastTime?: string | null;
}) {
  const { t, i18n } = useTranslation();
  const now = useNow();
  const unit = shownUnit(stored);
  const lang = i18n.language;
  const ageS = time == null ? null : ageSeconds(time, now);
  const stale = ageS != null && staleAfterS != null && ageS > staleAfterS;

  return (
    <div className={css.value} data-stale={stale || undefined}>
      <div className={css.label}>{label}</div>
      {value == null ? (
        <div className={css.none}>{lastTime ? t('state.dataTo', { time: formatEnd(lastTime, lang, timeLabel) }) : t('state.noData')}</div>
      ) : remark ? (
        <div className={css.number}>{told(t, `${formatShown(value, stored, lang, maxDigits)}${unit ? ` ${unit}` : ''}`, remark)}</div>
      ) : (
        <div
          className={css.number}
          title={
            compact
              ? `${formatNumber(value, lang, 0)}${of != null ? ` / ${formatNumber(of, lang, 0)}` : ''}`
              : undefined
          }
        >
          {compact ? formatCompact(value, lang) : formatShown(value, stored, lang, maxDigits)}
          {unit && <span className={css.unit}> {unit}</span>}
          {of != null && of > value && (
            <span className={css.unit}>
              {' '}
              {t('value.of', { total: compact ? formatCompact(of, lang) : formatNumber(of, lang, maxDigits) })}
            </span>
          )}
        </div>
      )}
      {time != null && ageS != null && (
        <time className={css.time} dateTime={new Date(time).toISOString()}>
          {stale
            ? t('state.stale', { age: formatAge(ageS, lang) })
            : t(sample ? 'value.lastSample' : 'value.asOf', { time: formatInstant(time, lang, timeLabel), age: formatAge(ageS, lang) })}
        </time>
      )}
    </div>
  );
}
