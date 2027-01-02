// The dashboard behind the situation board (D-090): the same warnings, events and risks as a list and on a map one can
// zoom, and for the chosen one everything there is to dig into: its curve against the thresholds, what the source says,
// what else happens nearby, the measuring places around it and how many people live in the danger area. The choice is
// in the address, which is how the board opens it: ?alert=7, ?warning=8,9 (ARSO's), ?event=1,2 or ?risk=flood&municipality=5.
import { lazy, Suspense, useMemo, useState, type ReactNode } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link } from '../components/Link';
import {
  useEntity,
  useExposure,
  useExposures,
  useMapSites,
  useMe,
  useQuantities,
  useSeries,
  type Alert,
  type MapSite,
} from '../api/queries';
import { AlertIcon } from '../components/alerts/AlertIcon';
import { detailOf, glyphOf, measuredIn, shapeOf } from '../components/alerts/kinds';
import { standsFor } from '../components/alerts/worst';
import { Attribution } from '../components/Attribution';
import { eventColour, quakeColour } from '../colours';
import { Glyph } from '../components/board/Glyph';
import { EXTENT, RISKS } from '../components/board/risks';
import { kmBetween, useLive, type LiveAlert, type LiveEvent } from '../components/board/live';
import { within, type Risk } from '../components/board/marks';
import { areaOf, byArea, SEVERITY_COLOUR, wordsOf, type Official } from '../components/board/official';
import { OfficialIcon } from '../components/board/OfficialIcon';
import { OwnOrigin, RiskProvenance, SourceProvenance } from '../components/board/Provenance';
import css from '../components/board/situation.module.css';
import { coverOf, MAPPED_IN_PART, roundPeople, START } from '../components/exposure/choice';
import { byFuel, listed, oneOfEachFuel, sampled, saysLittle, told } from '../components/remarks';
import { SeriesChart } from '../components/SeriesChart';
import { Answer, Failed, Loading } from '../components/states';
import { CutIcon } from '../components/cuts/CutIcon';
import { useCutPoints } from '../components/cuts/useCutPoints';
import { RoadIcon } from '../components/roadWeather/RoadIcon';
import { useNothing } from '../components/events/Access';
import { useReader } from '../components/events/EventPhases';
import { tell, type Reader } from '../eventLine';
import { formatAge, formatInstant, formatNumber, formatValue, plainCode } from '../format';
import { useTheme } from '../hooks';
import { placeName } from '../placeName';
import page from './page.module.css';

const LeafletMap = lazy(() => import('../components/map/Leaflet').then((m) => ({ default: m.LeafletMap })));

const SHOWN = ['all', 'alerts', 'events', 'risks'] as const;
type Shown = (typeof SHOWN)[number];
const NEAR_KM = 15;
type At = { lon: number; lat: number };
type Live = ReturnType<typeof useLive>;

export function SituationPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const live = useLive(lang);
  const me = useMe();
  const reader = useReader();
  const [theme] = useTheme();
  const [params, setParams] = useSearchParams();
  const [shown, setShown] = useState<Shown>('all');
  const nothing = useNothing();

  const askedId = Number(params.get('alert')) || null;
  const eventIds = useMemo(() => idsIn(params.get('event')), [params]);
  const warningIds = useMemo(() => idsIn(params.get('warning')), [params]);
  const risk = RISKS.find((r) => r === params.get('risk')) ?? null;
  const municipality = Number(params.get('municipality')) || null;
  const choose = (next: Record<string, string>) => setParams(next, { replace: true });

  const ours = useMemo(() => [...live.alerts, ...live.expected], [live.alerts, live.expected]);
  const alert = ours.find((a) => standsFor(a.alert, askedId))?.alert;
  const alertId = alert?.alert_id ?? askedId; // a link may be to a warning that an alarm has followed
  const events = live.events.filter((e) => eventIds.includes(e.event.event_id));
  const { power, road } = live;
  const onRoads = road.filter((w) => eventIds.includes(w.id));
  const cutsNow = useMemo(() => power.cuts.filter((c) => c.state !== 'announced'), [power.cuts]);
  const { points: cutPoints, words: cutWords } = useCutPoints(cutsNow);
  const listed = power.items.filter((c) => c.state !== 'announced');
  const cuts = power.items.filter((c) => eventIds.includes(c.e.event_id));
  const warnings = live.official.filter((o) => warningIds.includes(o.id));
  const chosen = alertId !== null || warningIds.length > 0 || eventIds.length > 0 || (risk !== null && municipality !== null);

  const dots = useMemo(
    () =>
      live.events.map((e) => ({
        id: e.event.event_id,
        lon: e.lon,
        lat: e.lat,
        colour: e.kind === 'quake' ? quakeColour(e.event.magnitude) : eventColour(e.kind),
        tip: Object.values(rowOf(e, live, reader)),
      })),
    [live, reader],
  );
  const areas = useMemo(
    () =>
      byArea(live.official).map((group) => ({
        ids: group.map((o) => o.id),
        geometry: group[0]!.geometry,
        colour: SEVERITY_COLOUR[group[0]!.severity],
        dashed: group[0]!.announced,
        selected: group.some((o) => warningIds.includes(o.id)),
        tip: [t('arso.by', { what: areaOf(group[0]!, lang) }), ...group.map((o) => `${titleOf(o, t)}, ${whenOf(o, t, lang)}`)],
      })),
    [live.official, warningIds, t, lang],
  );
  const marks = useMemo(
    () =>
      ours.flatMap(({ alert: a }) =>
        a.lon != null && a.lat != null
          ? [
              {
                id: a.alert_id,
                place: -a.alert_id, // told apart from the events, which are picked by their own number
                lon: a.lon,
                lat: a.lat,
                level: a.level,
                shape: shapeOf(a),
                glyph: glyphOf(a),
                expected: !!a.expected,
                tip: [a.title, a.expected ? t('expected.short') : t(`chart.level.${a.level}`)],
              },
            ]
          : [],
      ),
    [ours, t],
  );

  const ownRow = (a: LiveAlert) => (
    <Row
      key={a.alert.alert_id}
      icon={
        <AlertIcon
          shape={shapeOf(a.alert)}
          glyph={glyphOf(a.alert)}
          level={a.alert.level}
          expected={!!a.alert.expected}
        />
      }
      title={a.alert.place ? placeName(a.alert.place, t) : a.alert.title}
      more={`${t(`alertKind.${glyphOf(a.alert)}`)}, ${detailOf(a.alert, t, lang, live.now)}`}
      fresh={a.fresh}
      urgent={a.urgent}
      chosen={a.alert.alert_id === alertId}
      onClick={() => choose({ alert: String(a.alert.alert_id) })}
    />
  );

  return (
    <>
      <div className={css.top}>
        <div>
          <h1>{t('live.title')}</h1>
          <p className={css.lead}>{t('live.lead')}</p>
        </div>
        <Link to="/board">{t('nav.board')}</Link>
      </div>
      {me.data?.anonymous && <p className={css.note}>{t('live.loggedOut')}</p>}
      {live.failed && <p className={css.note}>{t('board.incomplete')}</p>}
      <div className={css.grid}>
        <section className={css.panel} aria-label={t('live.list')}>
          <div className={css.segment} role="group" aria-label={t('live.show')}>
            {SHOWN.map((s) => (
              <button key={s} type="button" aria-pressed={s === shown} onClick={() => setShown(s)}>
                {t(`live.shown.${s}`)}
              </button>
            ))}
          </div>
          {live.loading ? (
            <Loading />
          ) : (
            <div className={css.lists}>
              {(shown === 'all' || shown === 'alerts') && (
                <List title={t('live.shown.alerts')} empty={t('alerts.none')} n={live.alerts.length + live.official.length}>
                  {live.alerts.filter((a) => a.urgent).map(ownRow)}
                  {live.official.map((o) => (
                    <Row
                      key={`o${o.id}`}
                      icon={<OfficialIcon {...o} />}
                      title={t('arso.by', { what: t(`arso.kind.${o.hazard}`) })}
                      more={`${areaOf(o, lang)}, ${t(`arso.severity.${o.severity}`)}, ${whenOf(o, t, lang)}`}
                      fresh={o.fresh}
                      chosen={warningIds.includes(o.id)}
                      onClick={() => choose({ warning: String(o.id) })}
                    />
                  ))}
                  {live.alerts.filter((a) => !a.urgent).map(ownRow)}
                </List>
              )}
              {(shown === 'all' || shown === 'alerts') && (
                <List title={t('expected.title')} empty={t('expected.none')} n={live.expected.length}>
                  {live.expected.map(ownRow)}
                </List>
              )}
              {(shown === 'all' || shown === 'events') && (
                <List title={t('live.shown.events')} empty={me.data?.anonymous ? t('incidents.loggedOut') : nothing('incidents', t('live.noEvents'))} n={live.events.length + road.length}>
                  {road.map(({ e, kind }) => {
                    const { name, where, when, more } = tell(e, reader);
                    return (
                      <Row
                        key={e.event_id}
                        icon={<RoadIcon kind={kind} />}
                        title={where ? `${name}: ${where}` : name}
                        more={[when, ...more].filter(Boolean).join(' · ')}
                        chosen={eventIds.includes(e.event_id)}
                        onClick={() => choose({ event: String(e.event_id) })}
                      />
                    );
                  })}
                  {[...live.events].sort((a, b) => Number(a.over) - Number(b.over)).map((e) => (
                    <Row
                      key={e.event.event_id}
                      icon={<Glyph of={e.kind} magnitude={e.event.magnitude} />}
                      {...rowOf(e, live, reader)}
                      fresh={e.fresh}
                      chosen={eventIds.includes(e.event.event_id)}
                      onClick={() => choose({ event: String(e.event.event_id) })}
                    />
                  ))}
                </List>
              )}
              {(shown === 'all' || shown === 'events') && power.may && (
                <>
                  <List title={t('cuts.title')} empty={t('cuts.none')} n={listed.length}>
                    {listed.map((c) => {
                      const { name, where, when, more } = tell(c.e, reader);
                      return (
                        <Row
                          key={c.e.event_id}
                          icon={<CutIcon state={c.state} near={c.e.geom_quality !== 'exact'} />}
                          title={where ? `${name}: ${where}` : name}
                          more={[when, ...more].join(' · ')}
                          chosen={eventIds.includes(c.e.event_id)}
                          onClick={() => choose({ event: String(c.e.event_id) })}
                        />
                      );
                    })}
                  </List>
                  <p className={css.quiet}>{t(power.celje ? 'map.cutsAdmin' : 'map.cutsMissing')}</p>
                </>
              )}
              {(shown === 'all' || shown === 'risks') && (
                <List title={t('live.shown.risks')} empty={t('state.noData')} n={live.risks.length}>
                  {live.risks.map((r) => (
                    <Row
                      key={`${r.risk}-${r.row.municipality_id}`}
                      icon={<Glyph of={r.risk} />}
                      title={r.row.municipality ?? ''}
                      more={t(`board.risk.${r.risk}.${r.degree}`, { n: formatNumber(roundPeople(r.row.people!), lang) })}
                      chosen={r.risk === risk && r.row.municipality_id === municipality}
                      onClick={() => choose({ risk: r.risk, municipality: String(r.row.municipality_id) })}
                    />
                  ))}
                </List>
              )}
            </div>
          )}
        </section>

        <div className={css.main}>
          <div className={css.map} data-alone={!chosen || undefined}>
            <Suspense fallback={<Loading />}>
              <LeafletMap
                base={live.base}
                areas={areas}
                onPickArea={(ids) => choose({ warning: ids.join(',') })}
                dots={dots}
                alerts={marks}
                cuts={cutPoints}
                cutWords={cutWords}
                road={road}
                cells={[]}
                cellDeg={0.05}
                selected={events[0]?.event.event_id ?? null}
                basemap="muted"
                dark={theme === 'dark'}
                onPick={(id) => choose(id < 0 ? { alert: String(-id) } : { event: String(id) })}
                label={t('live.map')}
              />
            </Suspense>
          </div>
          {!chosen && <p className={css.hint}>{t('live.choose')}</p>}
          {alertId !== null && !live.loading && (alert ? <AlertDetail key={alertId} alert={alert} live={live} /> : <Gone />)}
          {warningIds.length > 0 &&
            !live.loading &&
            (warnings.length ? <OfficialDetail key={warningIds.join()} warnings={warnings} live={live} /> : <Gone />)}
          {eventIds.length > 0 &&
            !live.loading &&
            (events.length ? (
              <EventDetail key={eventIds.join()} events={events} live={live} />
            ) : cuts.length ? (
              <Told key={eventIds.join()} title={t('cuts.title')} sources={[...new Set(cuts.map((c) => c.e.source))]} how={t('provenance.cuts')} events={cuts.map((c) => c.e)} at={cutsNow.find((c) => eventIds.includes(c.e.event_id))} live={live} />
            ) : onRoads.length ? (
              <Told key={eventIds.join()} title={t('live.roadWeather')} sources={['nap']} how={t('provenance.eventHow')} events={onRoads.map((w) => w.e)} at={onRoads[0]} live={live} />
            ) : (
              !power.pending && <Gone />
            ))}
          {risk && municipality && <RiskDetail key={`${risk}${municipality}`} first={risk} id={municipality} live={live} />}
          <Attribution credits={[...new Map(live.credits.map((c) => [c.source, c])).values()]} />
        </div>
      </div>
    </>
  );
}

/** Where it is: what the source says, else the municipality on the map. */
const toldOf = (e: LiveEvent, live: Live, reader: Reader) => {
  const told = tell(e.event, reader);
  return { ...told, where: told.where || placeOf(e, live) };
};

function rowOf(e: LiveEvent, live: Live, reader: Reader): { title: string; more: string } {
  const { name, where, when, more } = toldOf(e, live, reader);
  return { title: where ? `${name}: ${where}` : name, more: [when, ...more, e.over && reader.t('live.over')].filter(Boolean).join(' · ') };
}

const idsIn = (list: string | null) =>
  (list ?? '')
    .split(',')
    .map(Number)
    .filter((n) => Number.isInteger(n) && n > 0);

const titleOf = (o: Official, t: TFunction) => `${t(`arso.kind.${o.hazard}`)}, ${t(`arso.severity.${o.severity}`)}`;

/** Until when, or from when to when for one that has not begun. */
function whenOf(o: Official, t: TFunction, lang: string): string {
  const until = o.end ? t('arso.until', { time: formatInstant(o.end, lang) }) : '';
  return o.announced ? `${t('arso.from', { time: formatInstant(o.start, lang) })} ${until}`.trim() : until;
}

function placeOf(e: LiveEvent, live: Live): string {
  const told = e.event.attrs.municipality;
  return typeof told === 'string' ? told : (live.municipalityAt(e.lon, e.lat)?.name ?? '');
}

function List({ title, empty, n, children }: { title: string; empty: string; n: number; children: ReactNode }) {
  const { i18n } = useTranslation();
  return (
    <>
      <h2 className={css.listTitle}>
        {title} <span>{formatNumber(n, i18n.language)}</span>
      </h2>
      {n === 0 ? <p className={css.quiet}>{empty}</p> : <ul className={css.list}>{children}</ul>}
    </>
  );
}

function Row(p: {
  icon: ReactNode;
  title: string;
  more: string;
  fresh?: boolean;
  urgent?: boolean;
  chosen: boolean;
  onClick: () => void;
}) {
  const { t } = useTranslation();
  return (
    <li>
      <button type="button" className={css.row} aria-pressed={p.chosen} data-urgent={p.urgent || undefined} onClick={p.onClick}>
        <span className={css.icon}>{p.icon}</span>
        <span className={css.text}>
          <b>{p.title}</b>
          <small>{p.more}</small>
        </span>
        {p.fresh && <span className={css.new}>{t('live.new')}</span>}
      </button>
    </li>
  );
}

function Gone() {
  const { t } = useTranslation();
  return (
    <p className={css.card}>
      {t('live.gone')} <Link to="/alerts?state=closed">{t('live.past')}</Link>
    </p>
  );
}

function AlertDetail({ alert: a, live }: { alert: Alert; live: Live }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  const series = useSeries(a.series_id ?? 0, a.series_id != null);
  const at = a.lon != null && a.lat != null ? { lon: a.lon, lat: a.lat } : null;
  const measured = measuredIn(a, lang);
  const name = a.quantity ? (quantities.data?.get(a.quantity)?.name ?? plainCode(a.quantity)) : '';
  return (
    <>
      <section className={css.card} data-level={a.level}>
        <header className={css.head}>
          <AlertIcon shape={shapeOf(a)} glyph={glyphOf(a)} level={a.level} size={40} expected={!!a.expected} />
          <div>
            <h2>{a.title}</h2>
            <p>
              {a.expected ? t('expected.short') : t(`chart.level.${a.level}`)}, {detailOf(a, t, lang, live.now)}
            </p>
          </div>
        </header>
        {a.text && <p>{a.text}</p>}
        <dl className={page.facts}>
          <dt>{t(a.expected ? 'live.issued' : 'alertsPage.opened')}</dt>
          <dd>{formatInstant(a.expected?.issued ?? a.opened_at, lang)}</dd>
          {/* of an expected one the peak is in its line above; `peak_value` is only the highest that any run expected */}
          {!a.expected && a.peak_value != null && (
            <>
              <dt>{t('alertsPage.peak')}</dt>
              <dd>
                {measured(a.peak_value)}
                {a.peak_ts && `, ${formatInstant(a.peak_ts, lang)}`}
              </dd>
            </>
          )}
          {a.basis && (
            <>
              <dt>{t('alertsPage.basis')}</dt>
              <dd>{a.basis}</dd>
            </>
          )}
        </dl>
        {a.series_id != null && (
          <Answer query={series}>{(data) => <SeriesChart series={data} label={name || a.title} />}</Answer>
        )}
        <SourceProvenance
          source={series.data?.source}
          title={t('provenance.measured')}
          how={t('provenance.measuredHow')}
          dates={
            !a.expected && a.last_ts ? [t('provenance.lastValue', { time: formatInstant(a.last_ts, lang) })] : []
          }
        >
          {a.expected ? (
            <OwnOrigin
              title={t('provenance.forecast')}
              how={t(a.expected.model.endsWith('_nwp') ? 'provenance.forecastWeather' : 'provenance.forecastHow', { model: a.expected.model, time: formatInstant(a.expected.issued, lang) })}
            />
          ) : (
            <OwnOrigin title={t('provenance.rule')} how={t('provenance.ruleHow')} />
          )}
        </SourceProvenance>
        <p className={css.links}>
          {a.series_id != null && <Link to={`/series/${a.series_id}`}>{t('alertsPage.series')}</Link>}
          {a.entity_id != null && <Link to={`/entities/${a.entity_id}`}>{t('live.station')}</Link>}
          <Link to="/alerts">{t('live.allAlerts')}</Link>
        </p>
      </section>
      {at && <Around at={at} live={live} skipAlert={a.alert_id} skipSite={a.entity_id ?? undefined} />}
    </>
  );
}

/** What ARSO says, in its own words, and what is going on inside its area. */
function OfficialDetail({ warnings, live }: { warnings: Official[]; live: Live }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const inside = (p: At) => warnings.some((o) => within(p.lon, p.lat, o.geometry));
  const alerts = [...live.alerts, ...live.expected].filter(({ alert: a }) => a.lon != null && a.lat != null && inside({ lon: a.lon, lat: a.lat }));
  const events = live.events.filter(inside);
  const foreign = lang === 'sl' ? 'en' : 'sl';
  return (
    <>
      {warnings.map((o) => {
        const [headline, text, advice] = [wordsOf(o, 'headline', lang), wordsOf(o, 'text', lang), wordsOf(o, 'advice', lang)];
        const say = (v: unknown) => (typeof v === 'string' ? v : '');
        const issued = say(o.attrs.issued);
        const web = say(o.attrs.web);
        return (
          <section key={o.id} className={css.card}>
            <header className={css.head}>
              <span className={css.icon}>
                <OfficialIcon {...o} />
              </span>
              <div>
                <h2>
                  {t('arso.by', { what: `${t(`arso.kind.${o.hazard}`)}, ${areaOf(o, lang)}` })}
                </h2>
                <p>
                  {t(`arso.severity.${o.severity}`)}, {t(o.announced ? 'arso.announced' : 'arso.inForce')}
                </p>
              </div>
            </header>
            {[headline, text, advice].map(
              (w, i) =>
                w.text && (
                  <p key={i} lang={w.other ? foreign : lang}>
                    {i === 0 ? <b>{w.text}</b> : w.text}
                  </p>
                ),
            )}
            {(headline.other || text.other || advice.other) && <p className={css.quiet}>{t('arso.otherLanguage')}</p>}
            <dl className={page.facts}>
              <dt>{t('arso.validity')}</dt>
              <dd>
                {formatInstant(o.start, lang)}
                {o.end && ` – ${formatInstant(o.end, lang)}`}
              </dd>
              <dt>{t('arso.issuer')}</dt>
              <dd>
                {[say(o.attrs.issuer), issued && formatInstant(issued, lang)].filter(Boolean).join(', ')}
              </dd>
            </dl>
            <SourceProvenance source="meteoalarm" title={t('provenance.official')} how={t('provenance.officialHow')} />
            {/^https?:/.test(web) && (
              <p className={css.links}>
                <a href={web} target="_blank" rel="noreferrer noopener">
                  {t('arso.page')}
                </a>
              </p>
            )}
          </section>
        );
      })}
      <section className={css.card}>
        <h2>{t('arso.inside')}</h2>
        {alerts.length + events.length === 0 ? (
          <p className={css.quiet}>{t('arso.nothingInside')}</p>
        ) : (
          <ul className={css.near}>
            {alerts.map(({ alert: a }) => (
              <li key={`a${a.alert_id}`}>
                <Link to={`/situation?alert=${a.alert_id}`}>{a.title}</Link> <span>{detailOf(a, t, lang, live.now)}</span>
              </li>
            ))}
            {events.slice(0, 20).map((e) => (
              <li key={`e${e.event.event_id}`}>
                <Link to={`/situation?event=${e.event.event_id}`}>{t(`board.kind.${e.kind}`)}</Link>{' '}
                <span>{[placeOf(e, live), formatInstant(e.event.t_start, lang)].filter(Boolean).join(', ')}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function EventDetail({ events, live }: { events: LiveEvent[]; live: Live }) {
  const reader = useReader();
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const text = (e: LiveEvent, key: string) => {
    const v = e.event.attrs[key];
    return typeof v === 'string' ? v : '';
  };
  const first = events[0]!;
  return (
    <>
      {events.map((e) => {
        const said = text(e, lang === 'sl' ? 'text_sl' : 'text_en') || text(e, 'text_sl');
        const kind = text(e, 'subtype_name');
        const facts: [string, string][] = [
          [t('live.began'), toldOf(e, live, reader).when],
          [t('live.state'), t(e.over ? 'live.over' : 'live.ongoing')],
          [t('exposure.municipality'), placeOf(e, live)],
          [t('live.road'), text(e, 'road')],
          [t('live.kind'), kind],
          [t('live.magnitude'), e.event.magnitude != null ? formatNumber(e.event.magnitude, lang, 1) : ''],
        ];
        return (
          <section key={e.event.event_id} className={css.card}>
            <header className={css.head}>
              <span className={css.icon}>
                <Glyph of={e.kind} magnitude={e.event.magnitude} />
              </span>
              <div>
                <h2>{t(`board.kind.${e.kind}`)}</h2>
                <p>{e.event.lon == null ? t('live.placeUnknown') : placeOf(e, live)}</p>
              </div>
            </header>
            {said && <p>{said}</p>}
            <dl className={page.facts}>
              {facts
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k} className={css.fact}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
            </dl>
            <SourceProvenance
              source={e.event.source}
              title={t('provenance.event')}
              how={t(e.event.geom_quality === 'exact' ? 'provenance.eventHow' : 'provenance.eventNear')}
              dates={[
                t('provenance.received', { time: formatInstant(e.event.first_seen, lang) }),
                t('provenance.confirmed', { time: formatInstant(e.event.last_seen, lang) }),
              ]}
            />
          </section>
        );
      })}
      <Around at={first} live={live} skipEvents={events.map((e) => e.event.event_id)} />
    </>
  );
}

/** Events that are told in a line each: power cuts, weather on the roads. */
function Told({ title, sources, how, events, at, live }: { title: string; sources: string[]; how: string; events: LiveEvent['event'][]; at?: At; live: Live }) {
  const reader = useReader();
  const { t, i18n } = useTranslation();
  const newest = Math.max(...events.map((e) => Date.parse(e.last_seen)));
  return (
    <>
      <section className={css.card}>
        <h2>{title}</h2>
        <ul className={css.near}>
          {events.map((e) => {
            const { name, where, when, more } = tell(e, reader);
            return (
              <li key={e.event_id}>
                <b>{where ? `${name}: ${where}` : name}</b>{' '}
                <span>{[when, ...more, e.geom_quality !== 'exact' && t(e.lon == null ? 'cuts.nowhere' : 'cuts.near')].filter(Boolean).join(' · ')}</span>
              </li>
            );
          })}
        </ul>
        <SourceProvenance
          source={sources[0]}
          also={sources.slice(1)}
          title={t('provenance.event')}
          how={how}
          dates={[t('provenance.confirmed', { time: formatInstant(new Date(newest).toISOString(), i18n.language) })]}
        />
      </section>
      {at && <Around at={at} live={live} />}
    </>
  );
}

function RiskDetail({ first, id, live }: { first: Risk; id: number; live: Live }) {
  const { t } = useTranslation();
  const name = live.municipalities.get(id)?.name;
  const centre = live.centres.get(id);
  return (
    <>
      <section className={css.card}>
        <header className={css.head}>
          <span className={css.icon}>
            <Glyph of={first} />
          </span>
          <div>
            <h2>{name ?? t('exposure.municipality')}</h2>
            <p>{t('live.riskNote')}</p>
          </div>
        </header>
        <Exposed id={id} first={first} />
      </section>
      {centre && <Around at={{ lon: centre[0], lat: centre[1] }} live={live} exposed={false} />}
    </>
  );
}

/** People and buildings of a municipality in each danger area, with the way to the exposure dashboard. */
function Exposed({ id, first }: { id: number; first?: Risk }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const me = useMe();
  const inside = {
    flood: useExposure('flood', START.flood, 'municipality'),
    landslide: useExposure('landslide', START.landslide, 'municipality'),
    wildfire: useExposure('wildfire', START.wildfire, 'municipality'),
  };
  // how much of the municipality the hazard's map covers: outside it nothing is known, which is not nobody
  const reach = {
    flood: useExposure('flood', 'valid', 'municipality'),
    landslide: useExposure('landslide', 'valid', 'municipality'),
    wildfire: null,
  };
  const order = first ? [first, ...RISKS.filter((r) => r !== first)] : RISKS;
  // the risk that was asked for at each of its extents, the others at the one shown first
  const extents = [EXTENT[first ?? 'flood'][1], EXTENT[first ?? 'flood'][2], EXTENT[first ?? 'flood'][3]];
  const wider = useExposures(first ? extents.map((degree) => ({ risk: first, degree })) : []);
  const lines = order.flatMap((r) =>
    r === first
      ? extents.map((degree, i) => ({ r, degree, items: wider.items[i], isError: wider.isError }))
      : [{ r, degree: START[r], items: inside[r].data?.items, isError: inside[r].isError }],
  );
  return (
    <>
      <table className={css.table}>
        <thead>
          <tr>
            <th>{t('exposure.hazard')}</th>
            <th className={css.num}>{t('exposure.measures.people')}</th>
            <th className={css.num}>{t('exposure.measures.buildings')}</th>
          </tr>
        </thead>
        <tbody>
          {lines.map(({ r, degree, items, isError }) => {
            const row = items?.find((x) => x.municipality_id === id);
            const waits = MAPPED_IN_PART[r] && !reach[r]?.data;
            const cover = MAPPED_IN_PART[r] ? coverOf(reach[r]?.data?.items ?? [])(id) : 1;
            const none = isError || reach[r]?.isError ? t('state.failed') : waits || !row ? '–' : t('exposure.unmapped');
            const known = row && !waits && cover > 0;
            return (
              <tr key={`${r}-${degree}`}>
                <td>
                  {t(`exposure.hazards.${r}`)}, {t(`exposure.degrees.${r}.${degree}`).toLocaleLowerCase(lang)}
                  {known && cover < 0.95 && (
                    <small>{t('exposure.partly', { share: formatNumber(100 * cover, lang, 0) })}</small>
                  )}
                </td>
                <td className={css.num}>{known ? formatNumber(roundPeople(row.people ?? 0), lang) : none}</td>
                <td className={css.num}>{known ? formatNumber(row.n, lang) : none}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {first && <p className={css.quiet}>{t(`live.extents.${first}`)}</p>}
      <RiskProvenance hazards={order} open={first !== undefined} />
      {me.data && !me.data.anonymous && (
        <p className={css.links}>
          <Link to={`/dashboards/exposure?hazard=${first ?? 'flood'}&municipality=${id}`}>{t('live.exposure')}</Link>
        </p>
      )}
    </>
  );
}

const NEAREST = 8;

/** What else there is around a place: warnings, events, measuring places with their data, people at risk. */
function Around({
  at,
  live,
  skipAlert,
  skipEvents = [],
  skipSite,
  exposed = true,
}: {
  at: At;
  live: Live;
  skipAlert?: number;
  skipEvents?: number[];
  skipSite?: number;
  exposed?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const sites = useMapSites();
  const [site, setSite] = useState<number | null>(null);
  const km = (p: At) => t('live.km', { n: formatNumber(kmBetween(at, p), lang, 0) });
  const near = <T,>(items: T[], where: (x: T) => At | null) =>
    items
      .flatMap((x) => {
        const p = where(x);
        return p && kmBetween(at, p) <= NEAR_KM ? [{ x, d: kmBetween(at, p), p }] : [];
      })
      .sort((a, b) => a.d - b.d);
  const alerts = near(
    [...live.alerts, ...live.expected].filter((a: LiveAlert) => a.alert.alert_id !== skipAlert),
    ({ alert: a }) => (a.lon != null && a.lat != null ? { lon: a.lon, lat: a.lat } : null),
  );
  const events = near(
    live.events.filter((e) => !skipEvents.includes(e.event.event_id)),
    (e) => e,
  );
  const measured = near(
    (sites.data?.sites ?? []).filter(
      (s: MapSite) =>
        s.entity_id !== skipSite &&
        s.groups.some((g) => g.kind === 'measured') &&
        s.last_ts != null &&
        live.now - Date.parse(s.last_ts) < 6 * 3_600_000, // measuring now, not an archive
    ),
    (s) => (s.lon != null && s.lat != null ? { lon: s.lon, lat: s.lat } : null),
  ).slice(0, NEAREST);
  const municipality = live.municipalityAt(at.lon, at.lat);
  const official = live.official.filter((o) => within(at.lon, at.lat, o.geometry));
  return (
    <>
      <section className={css.card}>
        <h2>{t('live.around', { km: NEAR_KM })}</h2>
        {official.length + alerts.length + events.length === 0 ? (
          <p className={css.quiet}>{t('live.nothingNear')}</p>
        ) : (
          <ul className={css.near}>
            {official.map((o) => (
              <li key={`o${o.id}`}>
                <Link to={`/situation?warning=${o.id}`}>{t('arso.by', { what: titleOf(o, t) })}</Link>{' '}
                <span>
                  {areaOf(o, lang)}, {whenOf(o, t, lang)}
                </span>
              </li>
            ))}
            {alerts.map(({ x, p }) => (
              <li key={`a${x.alert.alert_id}`}>
                <Link to={`/situation?alert=${x.alert.alert_id}`}>{x.alert.title}</Link> <span>{km(p)}</span>
              </li>
            ))}
            {events.slice(0, 12).map(({ x, p }) => (
              <li key={`e${x.event.event_id}`}>
                <Link to={`/situation?event=${x.event.event_id}`}>{t(`board.kind.${x.kind}`)}</Link>{' '}
                <span>
                  {formatInstant(x.event.t_start, lang)}, {km(p)}
                </span>
              </li>
            ))}
          </ul>
        )}
        <h3>{t('live.stations')}</h3>
        {sites.isPending ? (
          <Loading />
        ) : sites.isError ? (
          <Failed onRetry={() => void sites.refetch()} />
        ) : measured.length === 0 ? (
          <p className={css.quiet}>{t('live.noStations')}</p>
        ) : (
          <ul className={css.stations}>
            {measured.map(({ x, p }) => (
              <li key={x.entity_id}>
                <button
                  type="button"
                  aria-expanded={site === x.entity_id}
                  onClick={() => setSite((s) => (s === x.entity_id ? null : x.entity_id))}
                >
                  {x.name} <span>{km(p)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {site !== null && <Station key={site} id={site} />}
      </section>
      {exposed && municipality && (
        <section className={css.card}>
          <h2>{t('live.atRisk', { name: municipality.name })}</h2>
          <Exposed id={municipality.entity_id} />
        </section>
      )}
    </>
  );
}

/** The newest values of a measuring place, and the curve of the chosen one. */
function Station({ id }: { id: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const entity = useEntity(id, lang);
  const quantities = useQuantities(lang);
  const [chosen, setChosen] = useState<number | null>(null);
  return (
    <Answer query={entity}>
      {(data) => {
        const newest = data.series
          .filter((s) => s.kind === 'measured' && s.latest?.value != null)
          .sort((a, b) => Date.parse(b.latest!.ts) - Date.parse(a.latest!.ts));
        const live = byFuel(oneOfEachFuel(newest)).slice(0, 12);
        const nameOf = (s: (typeof live)[number]) => {
          const quantity = quantities.data?.get(s.quantity ?? '')?.name;
          const code = plainCode(s.quantity ?? s.variable ?? '');
          return saysLittle(s.quantity) ? listed(t, lang, s, quantity, code).name : (quantity ?? code);
        };
        const open = live.find((s) => s.series_id === (chosen ?? live[0]?.series_id));
        return (
          <div className={css.station}>
            <h3>
              <Link to={`/entities/${id}`}>{data.name}</Link>
            </h3>
            <ul className={css.values}>
              {live.map((s) => (
                <li key={s.series_id}>
                  <button type="button" aria-pressed={s === open} onClick={() => setChosen(s.series_id)}>
                    <small>{nameOf(s)}</small>
                    <b>
                      {told(t, formatValue(s.latest!.value!, s.unit, lang, 1), s.latest!.remark)}
                    </b>
                    <small>
                      {sampled(s)
                        ? t('value.lastSample', {
                            time: formatInstant(s.latest!.ts, lang),
                            age: formatAge((Date.now() - Date.parse(s.latest!.ts)) / 1000, lang),
                          })
                        : formatInstant(s.latest!.ts, lang)}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
            {open && <SeriesChart key={open.series_id} series={open} label={nameOf(open)} />}
          </div>
        );
      }}
    </Answer>
  );
}
