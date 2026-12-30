// What is going on in the municipality, and beside it when the neighbours are added: warnings, rivers and wells, air, events, and stations that are silent.
import { lazy, Suspense, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { useAlerts, useExpected, type LatestItem } from '../api/queries';
import { AlertList } from '../components/alerts/AlertList';
import { OfficialWarnings } from '../components/alerts/OfficialWarnings';
import { useOfficial } from '../components/alerts/useOfficial';
import { Attribution } from '../components/Attribution';
import { centreOf, within } from '../components/board/marks';
import { useIncidents } from '../components/board/useIncidents';
import { Answer, Loading } from '../components/states';
import { formatAge, formatNumber, formatTime, formatUnit } from '../format';
import { placeName } from '../placeName';
import { useLatestIn, useOrgSensors } from './api';
import { areaAt, nearby, useOrg, type Area } from './context';
import { LabSamples } from './LabSamples';
import { LocalSensors } from './LocalSensors';
import css from './org.module.css';

const Now = lazy(() => import('./Situation').then((m) => ({ default: m.Now })));

/** Rows of a card before it says how many more there are. */
const MOST = 8;
/** A value older than this is not "now". */
const OLD_S = 6 * 3600;

export function OrgOverview() {
  const { t } = useTranslation();
  const org = useOrg();
  return (
    <>
      <p className={css.lead}>{t('org.overview.lead', { neighbours: org.neighbours.map((n) => n.name).join(', '), count: org.neighbours.length })}</p>
      {org.modules.includes('situation') && (
        <section className={css.now} aria-label={t('org.nav.situation')}>
          <Suspense fallback={<Loading />}>
            <Now />
          </Suspense>
        </section>
      )}
      <div className={css.cards}>
        <Warnings />
        <Values title={t('org.overview.rivers')} quantities={['water_level', 'discharge']} none={t('org.overview.noRivers')} />
        <Values title={t('org.overview.air')} quantities={['pm10', 'pm2_5']} none={t('org.overview.noAir')} />
        <LocalSensors />
        <LabSamples />
        <Events />
        <Silent />
      </div>
      <p className={css.foot}>{t('org.for')}</p>
    </>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={css.card} aria-label={title}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

/** Where something lies: said only of a neighbour, for the rest is the municipality's own. */
function Beside({ area }: { area: Area }) {
  const org = useOrg();
  return area === org.municipality ? null : <small className={css.beside}>{area.name}</small>;
}

function Warnings() {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const alerts = useAlerts(['hazard'], i18n.language, true, org.ids);
  const expected = useExpected(i18n.language, org.ids);
  const { query, items } = useOfficial();
  const middle = centreOf(org.municipality.geometry);
  const at = middle ? { lon: middle[0], lat: middle[1] } : undefined;
  const official = at ? items.filter((o) => within(at.lon, at.lat, o.geometry)) : [];
  const open = nearby(org, (alerts.data?.items ?? []).filter((a) => a.level !== 'info')).map((x) => x.item);
  const coming = nearby(org, expected.data?.items ?? []).map((x) => x.item);
  const loading = alerts.isPending || expected.isPending || query.isPending;
  const failed = alerts.isError || expected.isError || query.isError;
  return (
    <Card title={t('org.overview.warnings')}>
      {at && <OfficialWarnings at={at} />}
      {open.length > 0 && <AlertList items={open.slice(0, MOST)} />}
      {coming.length > 0 && (
        <>
          <h3>{t('expected.title')}</h3>
          <AlertList items={coming.slice(0, MOST)} />
        </>
      )}
      {open.length + coming.length > 0 && (
        <p className={css.quiet}>
          <Link to="/alerts">{t('org.overview.allWarnings')}</Link>
        </p>
      )}
      {loading ? <p className={css.quiet}>{t('state.loading')}</p> : failed ? <p className={css.quiet}>{t('org.overview.partMissing')}</p> : official.length + open.length + coming.length === 0 && <p className={css.quiet}>{t('org.overview.noWarnings')}</p>}
    </Card>
  ); // prettier-ignore
}

/** The newest values of a few quantities at the stations there. */
function Values({ title, quantities, none }: { title: string; quantities: [string, string]; none: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const first = useLatestIn(quantities[0], org.ids);
  const second = useLatestIn(quantities[1], org.ids);
  const both = [first, second];
  const rows = both.flatMap((q, i) => nearby(org, q.data?.items ?? []).map((x) => ({ ...x, quantity: quantities[i]! })));
  // the quantities of a place stand together, the municipality's own places first
  const places = new Map<number, { area: Area; values: { quantity: string; item: LatestItem }[] }>();
  for (const { item, area, quantity } of [...rows.filter((r) => r.area === org.municipality), ...rows.filter((r) => r.area !== org.municipality)]) {
    const place = places.get(item.entity_id) ?? { area, values: [] };
    place.values.push({ quantity, item });
    places.set(item.entity_id, place);
  }
  const shown = [...places.entries()];
  return (
    <Card title={title}>
      {both.some((q) => q.isPending) && shown.length === 0 ? (
        <p className={css.quiet}>{t('state.loading')}</p>
      ) : (
        <>
          {shown.length > 0 && (
            <ul className={css.places}>
              {shown.map(([id, { area, values }]) => (
                <li key={id}>
                  <span>
                    <Link to={`/entities/${id}`}>{placeName(values[0]!.item.name, t)}</Link> <Beside area={area} />
                  </span>
                  <span className={css.values}>
                    {values.map(({ quantity, item }) => (
                      <Link key={item.series_id} to={`/series/${item.series_id}`} data-level={item.alert_level ?? undefined} data-old={item.age_s > OLD_S || undefined}>
                        <small>{t(`org.quantity.${quantity}`)}</small>{' '}
                        <b>{item.value == null ? '–' : `${formatNumber(item.value, lang, Math.abs(item.value) < 10 ? 2 : 0)} ${formatUnit(item.unit)}`.trim()}</b>
                        {item.age_s > OLD_S && <small>{formatAge(item.age_s, lang)}</small>}
                      </Link>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {both.some((q) => q.isError) ? <p className={css.quiet}>{t('org.overview.partMissing')}</p> : shown.length === 0 && <p className={css.quiet}>{none}</p>}
          <Attribution credits={shown.length > 0 ? both.flatMap((q) => q.data?.attribution ?? []) : []} />
        </>
      )}
    </Card>
  ); // prettier-ignore
}

/** The incidents of the last 24 hours; one known by its municipality only counts there. */
function Events() {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const { events, items } = useIncidents(org.ids);
  const areas = [org.municipality, ...org.neighbours];
  const here = items.flatMap(({ e, kind }) => {
    const area = areaAt(org, e) ?? (e.lon == null ? areas.find((a) => a.entity_id === e.entity_id) : undefined);
    return area ? [{ e, kind, area }] : [];
  });
  return (
    <Card title={t('org.overview.events')}>
      <Answer query={events}>
        {(page) =>
          here.length === 0 ? (
            <p className={css.quiet}>{t('org.overview.noEvents')}</p>
          ) : (
            <>
              <ul className={css.places}>
                {here.slice(0, MOST).map(({ e, kind, area }) => (
                  <li key={e.event_id}>
                    <Link to={`/situation?event=${e.event_id}`}>{t(`board.kind.${kind}`)}</Link>
                    <small>
                      {area.name}, {formatTime(e.t_start, i18n.language)}
                    </small>
                  </li>
                ))}
              </ul>
              {here.length > MOST && <p className={css.quiet}>{t('org.overview.more', { count: here.length - MOST })}</p>}
              <Attribution credits={page.attribution} />
            </>
          )
        }
      </Answer>
    </Card>
  );
}

function Silent() {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const sensors = useOrgSensors(org.slug, org.neighbours.length > 0 ? 'around' : 'own');
  const areas = [org.municipality, ...org.neighbours];
  return (
    <Card title={t('org.overview.silent')}>
      <Answer query={sensors}>
        {({ stations }) => {
          const silent = areas.flatMap((area) => stations.filter((s) => s.state === 'silent' && s.municipality_id === area.entity_id).map((s) => ({ s, area })));
          if (silent.length === 0) return <p className={css.quiet}>{t(stations.length > 0 ? 'org.overview.noSilent' : 'org.overview.noStations')}</p>;
          return (
            <>
              <ul className={css.places}>
                {silent.slice(0, MOST).map(({ s, area }) => (
                  <li key={s.entity_id}>
                    <span>
                      <Link to={`/entities/${s.entity_id}`}>{placeName(s.name, t)}</Link> <Beside area={area} />
                    </span>
                    {s.silent_since && <small>{t('org.overview.since', { time: formatTime(s.silent_since, i18n.language) })}</small>}
                  </li>
                ))}
              </ul>
              {silent.length > MOST && <p className={css.quiet}>{t('org.overview.more', { count: silent.length - MOST })}</p>}
            </>
          );
        }}
      </Answer>
    </Card>
  ); // prettier-ignore
}
