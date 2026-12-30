// Each measurement with its value now, what it means in plain words, and how it goes over a usual day.
import { useTranslation } from 'react-i18next';

import { Link } from '../../../components/Link';
import { formatTime } from '../../../format';
import org from '../../org.module.css';
import { scaleOf } from './Courses';
import { isOld, LEAST_DAYS, QUANTITIES, seriesOf, usualDay, type Entity, type Quantity, type UsualDay, type Values } from './data';
import css from './riverWater.module.css';
import { DIGITS, said } from './useNow';

export function Meanings({ entity, hours, now }: { entity: Entity; hours: Map<number, Values>; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  return (
    <div className={css.meanings}>
      {QUANTITIES.map((quantity) => {
        const s = seriesOf(entity, quantity);
        if (!s) return null;
        const data = hours.get(s.series_id);
        const day = data && usualDay(data.ts, data.value);
        const old = isOld(s.latest.ts, now);
        const title = t(`riverWater.name.${quantity}`);
        return (
          <section key={quantity} className={org.card} aria-label={title}>
            <h2>{title}</h2>
            <p className={css.value} data-old={old || undefined}>
              <Link to={`/series/${s.series_id}`}>{said(s.latest.value, s.unit, DIGITS[quantity], lang)}</Link>
              {old && <small> {formatTime(s.latest.ts, lang)}</small>}
            </p>
            <p className={css.about}>{t(`riverWater.means.${quantity}`)}</p>
            {day && day.days >= LEAST_DAYS && <DayChart day={day} quantity={quantity} unit={s.unit} title={title} />}
          </section>
        );
      })}
    </div>
  );
}

const [W, H] = [240, 80];
function DayChart({ day, quantity, unit, title }: { day: UsualDay; quantity: Quantity; unit: string | null | undefined; title: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const there = day.hours.flatMap((h, i) => (h ? [{ ...h, i }] : []));
  const [low, high] = scaleOf(there.flatMap((h) => [h.low, h.high]));
  const at = (i: number, v: number) => `${((i + 0.5) / 24) * W} ${(H - ((v - low) / (high - low)) * H).toFixed(1)}`;
  const top = there.reduce((a, h) => (h.mean > a.mean ? h : a));
  const least = there.reduce((a, h) => (h.mean < a.mean ? h : a));
  const say = (v: number) => said(v, unit, Math.max(1, DIGITS[quantity]), lang);
  const hour = (i: number) => `${i}–${i + 1} h`;
  return (
    <figure className={css.day}>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={t('riverWater.day.of', { what: title })}>
        {[6, 12, 18].map((h) => <path key={h} className={css.grid} d={`M${(h / 24) * W} 0V${H}`} />)}
        <path className={css.band} d={`M${there.map((h) => at(h.i, h.high)).join('L')}L${there.map((h) => at(h.i, h.low)).reverse().join('L')}Z`} />
        <path className={css.mean} d={`M${there.map((h) => at(h.i, h.mean)).join('L')}`} />
      </svg>
      <div className={css.clock} aria-hidden="true">{[0, 6, 12, 18, 24].map((h) => <span key={h}>{h}</span>)}</div>
      <figcaption>
        {t('riverWater.day.span', { low: say(least.mean), lowAt: hour(least.i), high: say(top.mean), highAt: hour(top.i) })} {t('riverWater.day.days', { count: day.days })}
      </figcaption>
    </figure>
  ); // prettier-ignore
}
