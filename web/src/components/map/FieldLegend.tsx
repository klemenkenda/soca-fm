// The scale of the quantity drawn over the whole country, what it was made from, and whose it is.
import { useTranslation } from 'react-i18next';

import type { MapField } from '../../api/queries';
import { formatNumber, formatTime, formatUnit } from '../../format';
import { Attribution, creditOf } from '../Attribution';
import { coloursOf } from './fields';
import css from './map.module.css';

export function FieldLegend({ field }: { field: MapField }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const unit = formatUnit(field.unit);
  const digits = field.unit === 'mm' ? 0 : 1;
  const say = (v: number) => `${formatNumber(v, lang, digits)} ${unit}`;
  const middle = (field.min + field.max) / 2;
  return (
    <section className={css.fieldLegend} aria-label={t('map.legend')}>
      <b>
        {t(`map.field.${field.id}`)}
        {field.id.endsWith('_climate') && `, ${t(`map.periods.${field.period}`)}`}
      </b>
      <div className={css.ramp} style={{ background: `linear-gradient(90deg, ${coloursOf(field).join(', ')})` }} />
      <div className={css.scale}>
        <span>{say(field.min)}</span>
        <span>{say(middle)}</span>
        <span>{say(field.max)}</span>
      </div>
      <p>
        {field.stations != null &&
          field.lowest != null &&
          field.highest != null &&
          t('map.fieldStations', {
            n: formatNumber(field.stations, lang),
            low: say(field.lowest),
            high: say(field.highest),
            time: field.time ? formatTime(field.time, lang) : '',
          })}
        {field.mean != null &&
          field.change != null &&
          t('map.fieldClimate', {
            mean: say(field.mean),
            change: `${field.change > 0 ? '+' : ''}${say(field.change)}`,
          })}
      </p>
      <p>{t('map.fieldSources', { names: [...new Set(field.attribution.map(creditOf))].join(', ') })}</p>
      <details>
        <summary>{t('map.fieldAbout')}</summary>
        <p>{t(`map.fieldNote.${field.id}`)}</p>
        <Attribution credits={field.attribution} />
      </details>
    </section>
  );
}
