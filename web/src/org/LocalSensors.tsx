// Two cards of the overview: how the water in the rivers is, one line for each gauge or sensor and those upstream below, and what the sensors in the towns say. Both read the list
// of the measuring places, which the overview has anyway: one that sends another of these quantities appears by itself.
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { useQuantities } from '../api/queries';
import { Attribution, CreditsBelow } from '../components/Attribution';
import { impossible, insteadOf } from '../components/possible';
import { told } from '../components/remarks';
import { ageSeconds, formatAge, formatLocalDay, formatNumber, formatTime, formatUnit } from '../format';
import { useNow } from '../hooks';
import { placeName } from '../placeName';
import { useOrgSensors, type OrgSeries, type OrgStation } from './api';
import { besideOf, useOrg } from './context';
import css from './org.module.css';
import { Rows } from './Rows';
import { Upstream } from './Upstream';
import './words';

/** The measurements of a card in their order, each with the digits that it is worth. */
const WATER = { water_level: 0, discharge: 1, water_temperature: 1, water_oxygen: 1, water_oxygen_saturation: 0, water_ph: 1, water_redox: 0 };
const TOWN = { air_temperature: 1, relative_humidity: 0, noise_level: 0 };
/** Values of a place that are further apart than this do not share a time. */
const TOGETHER_S = 3600;
/** What comes once a day is of a day, and has no hour. */
const DAILY_S = 82_800;

/** The level of a day and that of its night are two measurements, not two values of one. */
const wordOf = (s: OrgSeries) => (s.variable === 'noise_den' || s.variable === 'noise_night' ? s.variable : s.quantity!);

const levelOf = (s: OrgSeries) => (s.alerts.some((a) => a.level === 'alarm') ? 'alarm' : s.alerts.some((a) => a.level === 'warning') ? 'warning' : undefined);

/** From a file that somebody handed over: told with its date and hour, and never as the state of now. */
export const fromFile = (s: OrgSeries) => s.live === false;

/** One series for each measurement of a place: the newest, and of two equally new the one that comes more often. What is
 * not expected to come, such as a sample of last year, says nothing about now; what comes from files is told as such. */
export function valuesOf(station: OrgStation, digits: Record<string, number>): OrgSeries[] {
  const best = new Map<string, OrgSeries>();
  for (const s of station.series) {
    if (!s.quantity || !(s.quantity in digits) || (s.state === 'off' && !fromFile(s)) || !s.last_ts) continue;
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
      <Places title={t('org.overview.rivers')} digits={WATER} leaveOut="groundwater" none={t('org.overview.noRivers')} rivers />
      <Places title={t('orgLocal.town')} digits={TOWN} />
    </>
  );
}

/** Nothing at all where no place measures any of it: not every municipality has such sensors. */
function Places({ title, digits, leaveOut, none, rivers = false }: { title: string; digits: Record<string, number>; leaveOut?: string; none?: string; rivers?: boolean }) {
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
      return values.length > 0 ? [{ station, values, own: area === org.municipality, beside: besideOf(org, area, station.name) }] : [];
    }),
  );
  // sensors of the municipality itself, which tell how the water is and not only how high, come before the gauges
  const local = (r: (typeof rows)[number]) => Number(rivers && r.values.some((s) => s.quantity === 'water_oxygen'));
  if (rivers) rows.sort((a, b) => Number(b.own) - Number(a.own) || local(b) - local(a));
  if (rows.length === 0 && !none) return null;
  const from = new Set(rows.flatMap((r) => r.values.map((s) => s.source)));
  return (
    <section className={css.card} aria-label={title}>
      <h2>{title}</h2>
      <CreditsBelow>
      {rows.length === 0 && <p className={css.quiet}>{sensors.isPending ? t('state.loading') : sensors.isError ? t('org.overview.partMissing') : none}</p>}
      <Rows>
        {rows.map(({ station, values, beside }) => {
          const last = values.map((s) => s.last_ts!).reduce((a, b) => (Date.parse(a) > Date.parse(b) ? a : b));
          const file = values.every(fromFile);
          const time = formatTime(last, lang);
          const daily = values.every((s) => (s.interval_s ?? 0) >= DAILY_S);
          return (
            <li key={station.entity_id}>
              <span>
                <Link to={`/entities/${station.entity_id}`}>{placeName(station.name, t)}</Link> {file && station.river && <small>{station.river}</small>} {beside && <small className={css.beside}>{beside}</small>}
              </span>
              <small>{file ? t('orgLocal.fromFile', { time }) : daily ? formatLocalDay(last, lang) : time}</small>
              <span className={css.measured}>
                {values.map((s) => {
                  const behind = Date.parse(last) - Date.parse(s.last_ts!) > TOGETHER_S * 1000;
                  return (
                    <Link key={s.series_id} to={`/series/${s.series_id}`} data-old={s.state === 'silent' || fromFile(s) || undefined} data-level={levelOf(s)}>
                      <small>{t(`orgLocal.quantity.${wordOf(s)}`)}</small>{' '}
                      <b>
                        {impossible(s.last_value, s.unit, quantities.data?.get(s.quantity!))
                          ? t(insteadOf(s.quantity))
                          : s.last_value == null
                            ? '–'
                            : told(t, `${formatNumber(s.last_value, lang, digits[s.quantity!])} ${formatUnit(s.unit)}`.trim(), s.flag)}
                      </b>{' '}
                      {fromFile(s) ? !file && <small>{t('orgLocal.fromFile', { time: formatTime(s.last_ts!, lang) })}</small> : (behind || s.state === 'silent') && <small>{formatAge(ageSeconds(s.last_ts!, now), lang)}</small>}
                    </Link>
                  );
                })}
              </span>
            </li>
          );
        })}
      </Rows>
      {rivers && !sensors.isPending && <Upstream ours={new Set(stations.map((s) => s.entity_id))} />}
      {rows.length > 0 && <p className={css.quiet}>
        {t('orgLocal.raw')} {stations.some((x) => x.sources.some((s) => s.restricted && from.has(s.name))) && t('orgLocal.restricted')}
      </p>}
      <Attribution credits={(sensors.data?.attribution ?? []).filter((c) => from.has(c.source))} />
      </CreditsBelow>
    </section>
  ); // prettier-ignore
}
