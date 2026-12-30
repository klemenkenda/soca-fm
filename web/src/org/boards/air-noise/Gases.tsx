// Nitrogen dioxide and ozone at the stations of the municipality: how much there is now, and at what time of day. The day
// of work beside the day off shows the traffic. Ozone is told in the warm half of the year only.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../../../components/Link';
import { formatNumber } from '../../../format';
import { placeName } from '../../../placeName';
import org from '../../org.module.css';
import { sharedTime, spanOf } from '../hours';
import { lineOf } from '../traffic/Course';
import { whoNo2, type Gases as Data, type GasPlace } from './data';
import { dustOf } from './useNow';
import css from './air.module.css';

const HOURS = Array.from({ length: 24 }, (_, h) => h);
const KINDS = ['work', 'off'] as const;

export function Gases({ gases }: { gases: Data }) {
  const { t } = useTranslation();
  return (
    <section className={org.card} aria-label={t('airNoise.gases.title')}>
      <h2>{t('airNoise.gases.title')}</h2>
      {[...gases.no2, ...gases.o3].some((p) => p.closed) && <p className={css.lead}>{t('airNoise.gases.closed')}</p>}
      {gases.no2.length > 0 && <Nitrogen gases={gases} />}
      {gases.o3.length > 0 && <Ozone gases={gases} />}
    </section>
  );
}

function Name({ place }: { place: GasPlace }) {
  const { t } = useTranslation();
  const what = [t(place.official ? 'airNoise.official' : 'airNoise.gases.other'), place.closed && t('airNoise.gases.notPublic'), !place.own && t('airNoise.beside')];
  return (
    <span className={css.name}>
      <Link to={`/series/${place.series_id}`}>{placeName(place.name, t)}</Link>
      <small>{what.filter(Boolean).join(', ')}</small>
    </span>
  );
}

function When({ places }: { places: GasPlace[] }) {
  const { t } = useTranslation();
  const hour = sharedTime(places.filter((p) => p.value != null).map((p) => p.ts));
  return hour && <p className={css.when}>{t('airNoise.today.at', { hour: spanOf(hour) })}</p>;
}

function Nitrogen({ gases }: { gases: Data }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const of = (over: string, later: boolean) => gases.limits.no2?.find((l) => l.who === 'eu' && l.over === over && (l.from_year != null) === later);
  const later = of('day', true);
  const lines = [whoNo2(gases), later?.value].filter((v): v is number => v != null);
  const top = 1.08 * Math.max(...lines, ...gases.no2.map((p) => p.last_24h ?? 0));
  const said = (over: string, isLater: boolean) => {
    const l = of(over, isLater);
    return l && t(`airNoise.gases.eu.${over}${isLater ? 'Later' : ''}`, { value: dustOf(l.value, lang), n: l.times, year: l.from_year });
  };
  const hour = sharedTime(gases.no2.filter((p) => p.value != null).map((p) => p.ts));
  const courses = gases.no2.filter((p) => p.by_hour.work ?? p.by_hour.off);
  const most = 1.08 * Math.max(1, ...courses.flatMap((p) => KINDS.flatMap((k) => p.by_hour[k]?.means.map((m) => m ?? 0) ?? [])));
  return (
    <>
      <h3>{t('airNoise.gases.no2')}</h3>
      <p className={css.lead}>{t('airNoise.gases.no2Lead')}</p>
      <When places={gases.no2} />
      <p className={css.limits}>
        <span>{t('airNoise.limits.who', { value: dustOf(whoNo2(gases), lang) })}</span>
        {later && <span>{t('airNoise.limits.eu_later', { value: dustOf(later.value, lang), year: later.from_year })}</span>}
      </p>
      <ul className={css.rows}>
        {gases.no2.map((p) => (
          <li key={p.series_id}>
            <Name place={p} />
            <span className={css.track} aria-hidden="true">
              {lines.map((l) => <i key={l} style={{ left: `${(100 * l) / top}%` }} />)}
              {p.last_24h != null && <b data-above={p.last_24h > whoNo2(gases) || undefined} style={{ width: `${(100 * p.last_24h) / top}%` }} />}
            </span>
            <span className={css.value}>
              <b>{p.last_24h != null ? t('airNoise.gases.day', { value: dustOf(p.last_24h, lang) }) : t('airNoise.today.none')}</b>
              <small>
                {p.value != null ? t('airNoise.today.hour', { value: dustOf(p.value, lang) }) : t('airNoise.gases.noHour')}
                {p.value != null && p.ts !== hour && ` (${spanOf(p.ts)})`}
                {p.year_mean != null && `, ${t('airNoise.gases.year', { year: gases.year, value: dustOf(p.year_mean, lang) })}`}
              </small>
            </span>
          </li>
        ))}
      </ul>
      <p className={org.quiet}>{[said('hour', false), said('year', false), said('year', true)].filter(Boolean).join(' ')}</p>
      {courses.length > 0 && (
        <>
          <h4>{t('airNoise.gases.course')}</h4>
          <p className={css.lead}>{t('airNoise.gases.courseLead')}</p>
          <div className={css.pairs}>
            {courses.map((p) => (
              <figure key={p.series_id}>
                <figcaption>
                  <Name place={p} />
                </figcaption>
                <TwoDays place={p} top={most} />
              </figure>
            ))}
          </div>
        </>
      )}
    </>
  ); // prettier-ignore
}

/** The usual workday and the usual day off by the hour: every hour is read by the pointer, by touch and by a screen reader. */
function TwoDays({ place, top }: { place: GasPlace; top: number }) {
  const { t, i18n } = useTranslation();
  const [chosen, setChosen] = useState<number | null>(null);
  const lines = KINDS.flatMap((kind) => (place.by_hour[kind] ? [{ kind, ...place.by_hour[kind] }] : []));
  const says = (h: number) => {
    const of = lines.flatMap(({ kind, means }) => (means[h] != null ? [`${t(`airNoise.gases.${kind}`)} ${dustOf(means[h], i18n.language)}`] : []));
    return `${h}–${h + 1} h: ${of.join(', ') || t('airNoise.today.none')}`;
  };
  return (
    <>
      <div className={`${css.plot} ${css.course}`} onPointerLeave={() => setChosen(null)}>
        <svg viewBox="0 0 240 100" preserveAspectRatio="none" aria-hidden="true">
          {lines.map(({ kind, means }) => <path key={kind} data-line={kind} d={lineOf(means, top)} />)}
        </svg>
        <ul className={css.columns} aria-label={placeName(place.name, t)}>
          {HOURS.map((h) => (
            <li key={h} onPointerEnter={() => setChosen(h)} onPointerDown={() => setChosen(h)}>
              <span className={css.hidden}>{says(h)}</span>
            </li>
          ))}
        </ul>
      </div>
      <p className={css.ends} aria-hidden="true">
        <span>0 h</span>
        <span>12 h</span>
        <span>24 h</span>
      </p>
      <p className={css.read} aria-hidden="true">
        {chosen === null ? t('airNoise.gases.top', { value: formatNumber(top, i18n.language, 0) }) : says(chosen)}
      </p>
      <p className={css.legend}>
        {lines.map(({ kind, days }) => (
          <span key={kind} data-line={kind}>
            {t(`airNoise.gases.${kind}`)} ({t('airNoise.hours.from', { count: days, n: days })})
          </span>
        ))}
      </p>
    </>
  ); // prettier-ignore
}

function Ozone({ gases }: { gases: Data }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const limit = (over: string) => gases.limits.o3?.find((l) => l.over === over);
  const [eight, one] = [limit('eight_hours'), limit('hour')];
  const hour = sharedTime(gases.o3.filter((p) => p.value != null).map((p) => p.ts));
  if (!gases.ozone_season)
    return (
      <>
        <h3>{t('airNoise.gases.o3')}</h3>
        <p className={css.lead}>{t('airNoise.gases.winter', { places: gases.o3.map((p) => placeName(p.name, t)).join(', ') })}</p>
      </>
    );
  return (
    <>
      <h3>{t('airNoise.gases.o3')}</h3>
      <p className={css.lead}>{t('airNoise.gases.o3Lead', { eight: eight && dustOf(eight.value, lang), n: eight?.times, one: one && dustOf(one.value, lang) })}</p>
      <When places={gases.o3} />
      <ul className={css.rows}>
        {gases.o3.map((p) => (
          <li key={p.series_id} className={css.plain}>
            <Name place={p} />
            <span className={css.value}>
              <b>{p.value != null ? t('airNoise.today.hour', { value: dustOf(p.value, lang) }) : t('airNoise.gases.noHour')}</b>
              <small>
                {p.value != null && p.ts !== hour && `${spanOf(p.ts)}, `}
                {p.highest_8h != null ? t('airNoise.gases.eight', { value: dustOf(p.highest_8h, lang) }) : t('airNoise.today.none')}
              </small>
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}
