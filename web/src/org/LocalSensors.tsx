// Two cards of the overview: how the water in the rivers is, and what the sensors in the towns say. Both read the list
// of the measuring places, which the overview has anyway: one that sends another of these quantities appears by itself.
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { useQuantities } from '../api/queries';
import { Attribution } from '../components/Attribution';
import { impossible, insteadOf } from '../components/possible';
import { told } from '../components/remarks';
import { ageSeconds, formatAge, formatLocalDay, formatNumber, formatTime, formatUnit } from '../format';
import { useNow } from '../hooks';
import { placeName } from '../placeName';
import { useOrgSensors, type OrgSeries, type OrgStation } from './api';
import { useOrg } from './context';
import css from './org.module.css';
import './words';

/** The measurements of a card in their order, each with the digits that it is worth. */
const WATER = { water_oxygen: 1, water_oxygen_saturation: 0, water_temperature: 1, water_ph: 1, water_redox: 0 };
const TOWN = { air_temperature: 1, relative_humidity: 0, noise_level: 0 };
/** Values of a place that are further apart than this do not share a time. */
const TOGETHER_S = 3600;
/** What comes once a day is of a day, and has no hour. */
const DAILY_S = 82_800;

/** The level of a day and that of its night are two measurements, not two values of one. */
const wordOf = (s: OrgSeries) => (s.variable === 'noise_den' || s.variable === 'noise_night' ? s.variable : s.quantity!);

/** One series for each measurement of a place: the newest, and of two equally new the one that comes more often. What is
 * not expected to come, such as a sample of last year, says nothing about now. */
export function valuesOf(station: OrgStation, digits: Record<string, number>): OrgSeries[] {
  const best = new Map<string, OrgSeries>();
  for (const s of station.series) {
    if (!s.quantity || !(s.quantity in digits) || s.state === 'off' || !s.last_ts) continue;
    const other = best.get(wordOf(s));
    const newer = other ? Date.parse(s.last_ts) - Date.parse(other.last_ts!) || (other.interval_s ?? Infinity) - (s.interval_s ?? Infinity) : 1;
    if (newer > 0) best.set(wordOf(s), s);
  }
  const at = Object.keys(digits);
  return [...best.values()].sort((a, b) => at.indexOf(a.quantity!) - at.indexOf(b.quantity!) || wordOf(a).localeCompare(wordOf(b)));
}

export function LocalSensors() {
  const { t } = useTranslation();
  return (
    <>
      <Places title={t('orgLocal.water')} digits={WATER} leaveOut="groundwater" />
      <Places title={t('orgLocal.town')} digits={TOWN} />
    </>
  );
}

/** Nothing at all where no place measures any of it: not every municipality has such sensors. */
function Places({ title, digits, leaveOut }: { title: string; digits: Record<string, number>; leaveOut?: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const now = useNow();
  const quantities = useQuantities(lang);
  const sensors = useOrgSensors(org.slug, org.neighbours.length > 0 ? 'around' : 'own');
  const stations = sensors.data?.stations ?? [];
  const rows = [org.municipality, ...org.neighbours].flatMap((area) =>
    stations.flatMap((station) => {
      const values = station.municipality_id === area.entity_id && station.kind !== leaveOut ? valuesOf(station, digits) : [];
      return values.length > 0 ? [{ station, values, beside: area === org.municipality ? null : area.name }] : [];
    }),
  );
  if (rows.length === 0) return null;
  const from = new Set(rows.flatMap((r) => r.values.map((s) => s.source)));
  return (
    <section className={css.card} aria-label={title}>
      <h2>{title}</h2>
      <ul className={css.places}>
        {rows.map(({ station, values, beside }) => {
          const last = values.map((s) => s.last_ts!).reduce((a, b) => (Date.parse(a) > Date.parse(b) ? a : b));
          const daily = values.every((s) => (s.interval_s ?? 0) >= DAILY_S);
          return (
            <li key={station.entity_id}>
              <span>
                <Link to={`/entities/${station.entity_id}`}>{placeName(station.name, t)}</Link> {beside && <small className={css.beside}>{beside}</small>}
              </span>
              <small>{daily ? formatLocalDay(last, lang) : formatTime(last, lang)}</small>
              <span className={css.measured}>
                {values.map((s) => {
                  const behind = Date.parse(last) - Date.parse(s.last_ts!) > TOGETHER_S * 1000;
                  return (
                    <Link key={s.series_id} to={`/series/${s.series_id}`} data-old={s.state === 'silent' || undefined}>
                      <small>{t(`orgLocal.quantity.${wordOf(s)}`)}</small>{' '}
                      <b>
                        {impossible(s.last_value, s.unit, quantities.data?.get(s.quantity!))
                          ? t(insteadOf(s.quantity))
                          : s.last_value == null
                            ? '–'
                            : told(t, `${formatNumber(s.last_value, lang, digits[s.quantity!])} ${formatUnit(s.unit)}`.trim(), s.flag)}
                      </b>{' '}
                      {(behind || s.state === 'silent') && <small>{formatAge(ageSeconds(s.last_ts!, now), lang)}</small>}
                    </Link>
                  );
                })}
              </span>
            </li>
          );
        })}
      </ul>
      <p className={css.quiet}>
        {t('orgLocal.raw')} {stations.some((x) => x.sources.some((s) => s.restricted && from.has(s.name))) && t('orgLocal.restricted')}
      </p>
      <Attribution credits={(sensors.data?.attribution ?? []).filter((c) => from.has(c.source))} />
    </section>
  );
}
