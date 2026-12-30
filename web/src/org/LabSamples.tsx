// The last laboratory samples of the rivers. A sample is taken some times a year and tells of its day, not of today:
// so it has a card of its own, with the date before the values, and nothing is said of what they mean for the water.
import { useTranslation } from 'react-i18next';

import { Attribution } from '../components/Attribution';
import { Link } from '../components/Link';
import { told } from '../components/remarks';
import { formatLocalDay, formatNumber, formatUnit } from '../format';
import { placeName } from '../placeName';
import { useOrgSensors, type OrgSeries, type OrgStation } from './api';
import { useOrg } from './context';
import css from './org.module.css';
import { Rows } from './Rows';
import './words';

/** What is told at once; the rest is behind one line. */
const FIRST = ['water_oxygen', 'river_nitrate', 'water_ammonium', 'water_total_phosphorus_po4', 'water_bod5'];

/** The samples of a place, by their day in Slovenia (they are stamped with its midnight): the day of the newest, what was measured on it, and what only on an earlier day. */
export function samplesOf(station: OrgStation, lang: string) {
  const series = station.series.filter((s) => s.last_ts && s.last_value != null);
  if (station.kind !== 'water_quality' || series.length === 0) return null;
  const last = series.map((s) => s.last_ts!).reduce((a, b) => (Date.parse(a) > Date.parse(b) ? a : b));
  const day = formatLocalDay(last, lang);
  const rank = (s: OrgSeries) => (FIRST.includes(s.quantity ?? '') && formatLocalDay(s.last_ts!, lang) === day ? FIRST.indexOf(s.quantity!) : FIRST.length);
  const all = [...series].sort((a, b) => rank(a) - rank(b) || (a.quantity_name ?? '').localeCompare(b.quantity_name ?? '', lang));
  return { day, first: all.filter((s) => rank(s) < FIRST.length), rest: all.filter((s) => rank(s) === FIRST.length) };
}

export function LabSamples() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const sensors = useOrgSensors(org.slug, org.neighbours.length > 0 ? 'around' : 'own');
  const rows = [org.municipality, ...org.neighbours].flatMap((area) =>
    (sensors.data?.stations ?? []).flatMap((station) => {
      const samples = station.municipality_id === area.entity_id ? samplesOf(station, lang) : null;
      return samples ? [{ station, samples, beside: area === org.municipality ? null : area.name }] : [];
    }),
  );
  if (rows.length === 0) return null;
  const from = new Set(rows.flatMap((r) => r.station.sources.map((s) => s.name)));
  const values = (list: OrgSeries[], day: string) => (
    <span className={css.measured}>
      {list.map((s) => (
        <Link key={s.series_id} to={`/series/${s.series_id}`}>
          <small>{t(`orgLab.quantity.${s.quantity}`, { defaultValue: s.quantity_name ?? s.variable ?? '' })}</small>{' '}
          <b>{told(t, `${formatNumber(s.last_value!, lang, 3)} ${formatUnit(s.unit)}`.trim(), s.flag)}</b>{' '}
          {formatLocalDay(s.last_ts!, lang) !== day && <small>{formatLocalDay(s.last_ts!, lang)}</small>}
        </Link>
      ))}
    </span>
  );
  return (
    <section className={css.card} aria-label={t('orgLab.title')}>
      <h2>{t('orgLab.title')}</h2>
      <Rows most={4}>
        {rows.map(({ station, samples, beside }) => (
          <li key={station.entity_id}>
            <span>
              <Link to={`/entities/${station.entity_id}`}>{placeName(station.name, t)}</Link> {beside && <small className={css.beside}>{beside}</small>}
            </span>
            <small>{t('orgLab.last', { day: samples.day })}</small>
            {values(samples.first, samples.day)}
            {samples.rest.length > 0 && (
              <details className={css.rest}>
                <summary>{t('orgLab.rest', { count: samples.rest.length })}</summary>
                {values(samples.rest, samples.day)}
              </details>
            )}
          </li>
        ))}
      </Rows>
      <p className={css.quiet}>{t('orgLab.about')}</p>
      <Attribution credits={(sensors.data?.attribution ?? []).filter((c) => from.has(c.source))} />
    </section>
  );
}
