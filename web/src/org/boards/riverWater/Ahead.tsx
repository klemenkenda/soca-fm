// The next days: the temperature of the water at the municipality's own sensor, as forecast from its own measurements, and
// below it, as context, what is forecast at the nearest gauge on the same river.
import { useTranslation } from 'react-i18next';

import { useForecast } from '../../../api/queries';
import { Attribution } from '../../../components/Attribution';
import { Link } from '../../../components/Link';
import { dateFormat, formatTime, ZONE } from '../../../format';
import { placeName } from '../../../placeName';
import org from '../../org.module.css';
import { daysAhead, highestAhead, seriesOf, type Entity, type Forecast } from './data';
import css from './riverWater.module.css';
import { DIGITS, said } from './useNow';

export function Ahead({ entity, beside, now }: { entity: Entity; beside: Entity | undefined; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const water = seriesOf(entity, 'water_temperature');
  const answer = useForecast(water?.series_id ?? 0, water !== null).data;
  if (!water || !answer?.group) return null;
  const days = daysAhead(answer, now);
  const run = answer.forecast;
  const name = dateFormat(lang, { weekday: 'long', day: 'numeric', month: 'numeric', timeZone: ZONE });
  const say = (v: number) => said(v, water.unit, DIGITS.water_temperature, lang);
  return (
    <section className={org.card} aria-label={t('riverWater.ahead.title')}>
      <h2>{t('riverWater.ahead.title')}</h2>
      <p className={css.about}>
        <b>{t('riverWater.ahead.what')}</b> <Link to={`/series/${water.series_id}`}>{placeName(entity.name, t)}</Link> {run?.beside && <small className={css.mark}>{t('riverWater.ahead.own')}</small>}
      </p>
      {days.length === 0 ? (
        <p>{t('riverWater.ahead.none')}</p>
      ) : (
        <>
          <ul className={css.days}>
            {days.map((d) => (
              <li key={d.at}>
                <span>{d.today ? t('riverWater.ahead.today') : name.format(d.at)}</span>
                <b>{say(d.p50)}</b>
                <small>{t('riverWater.ahead.band', { low: say(d.p10), high: say(d.p90) })}</small>
              </li>
            ))}
          </ul>
          <p className={css.about}>{t('riverWater.ahead.lead')}</p>
          <p className={org.quiet}>
            {t('riverWater.ahead.from', { time: formatTime(run!.issue_time, lang) })} <Made beside={run!.beside} />
          </p>
        </>
      )}
      {beside && <Gauge gauge={beside} now={now} />}
    </section>
  ); // prettier-ignore
}

/** What the forecast was made from, also when the gauge had to fill hours that the sensor did not send. */
function Made({ beside }: { beside: NonNullable<Forecast['forecast']>['beside'] }) {
  const { t } = useTranslation();
  if (!beside || beside.filled_hours === 0) return t('riverWater.ahead.whole');
  const gauge = beside.gauge ? placeName(beside.gauge, t) : t('riverWater.ahead.unnamed');
  return t(beside.filled_hours >= beside.hours ? 'riverWater.ahead.filledAll' : 'riverWater.ahead.filled', { n: beside.filled_hours, of: beside.hours, gauge });
}

function Gauge({ gauge, now }: { gauge: Entity; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [flow, level] = [seriesOf(gauge, 'discharge'), seriesOf(gauge, 'water_level')];
  const flows = useForecast(flow?.series_id ?? 0, flow !== null).data;
  const levels = useForecast(level?.series_id ?? 0, level !== null).data;
  const rows = ([[flow, flows, 'flow', 1], [level, levels, 'level', 0]] as const).flatMap(([s, forecast, what, digits]) => {
    const high = highestAhead(forecast, now);
    return s && high ? [{ s, what, digits, high, rises: high.value > s.latest.value * 1.02 }] : [];
  }); // prettier-ignore
  if (rows.length === 0) return null;
  return (
    <div className={css.context}>
      <h3>
        {t('riverWater.ahead.gauge')} <Link to={`/entities/${gauge.entity_id}`}>{placeName(gauge.name, t)}</Link>
      </h3>
      <ul>
        {rows.map(({ s, what, digits, high, rises }) => (
          <li key={what}>
            {t(`riverWater.name.${what}`)}: {t(rises ? 'riverWater.ahead.rises' : 'riverWater.ahead.steady', { now: said(s.latest.value, s.unit, digits, lang), high: said(high.value, s.unit, digits, lang), time: formatTime(high.ts, lang) })}
          </li>
        ))}
      </ul>
      <Attribution credits={gauge.attribution} />
    </div>
  ); // prettier-ignore
}
