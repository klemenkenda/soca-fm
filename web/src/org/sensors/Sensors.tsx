// The measuring places of a municipality for those who look after it, not for programmers: how many work, which
// need a look and whose they are; then each with its measurements.
import '../words';

import { useCallback, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../../components/Link';
import { useMapBase, useQuantities } from '../../api/queries';
import { Attribution } from '../../components/Attribution';
import { LeafletMap, type Dot } from '../../components/map/Leaflet';
import { TypeWord } from '../../components/map/PlantSign';
import { impossible, insteadOf } from '../../components/possible';
import { saysLittle, told } from '../../components/remarks';
import { Answer } from '../../components/states';
import { StateIcon } from '../../components/status/StateIcon';
import { ageSeconds, formatAge, formatDuration, formatNumber, formatSpan, formatTime, formatUnit, plainCode, seriesLabel } from '../../format';
import { useNow, useTheme } from '../../hooks';
import { placeName } from '../../placeName';
import page from '../../pages/page.module.css';
import { useOrgSensors } from '../api';
import { useOrg } from '../context';
import { notesOf, onlyFiles } from '../files';
import { useFocus } from '../maps/focusOf';
import { COLOUR, inOrder, lacking, MARK, says, shortOwner, STATES, toLookAt, whatOf, type Measurement, type Sensors as Found, type State, type Station, type What } from './data';
import css from './sensors.module.css';

const NONE: never[] = [];
/** More places than this are searched. */
const MANY = 12;

function useNameOf() {
  const { i18n } = useTranslation();
  const lang = i18n.language;
  // the registry has the names of series mostly in English: in Slovenian the quantity says what it is, but not of which fuel a price is
  return (s: Measurement) =>
    lang === 'sl' && saysLittle(s.quantity) && s.name_sl ? s.name_sl : lang === 'sl' && s.quantity_name ? s.quantity_name : seriesLabel(s, s.quantity_name ?? plainCode(s.variable ?? s.quantity ?? ''));
}

function Row({ s, now }: { s: Measurement; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const nameOf = useNameOf();
  const quantity = useQuantities(lang).data?.get(s.quantity ?? '');
  return (
    <tr>
      <td>
        <Link to={`/series/${s.series_id}`}>{nameOf(s)}</Link>
        {s.marks?.map((m) => <small key={m.name}>{t('orgSensors.mark', { name: m.name, value: `${formatNumber(m.value, lang)} ${formatUnit(s.unit)}`.trim() })}</small>)}
        {s.interval_s != null && <small>{t('orgSensors.usual', { every: formatSpan(s.interval_s, lang) })}</small>}
      </td>
      <td>
        {impossible(s.last_value, s.unit, quantity)
          ? t(insteadOf(s.quantity))
          : s.last_value != null
            ? told(t, `${formatNumber(s.last_value, lang)} ${formatUnit(s.unit)}`.trim(), s.flag)
            : '–'}
      </td>
      <td>{s.last_ts ? <span title={formatTime(s.last_ts, lang)}>{formatAge(ageSeconds(s.last_ts, now), lang)}</span> : '–'}</td>
      <td>
        {t(`orgSensors.state.${s.state}`)}
        {s.reason && <small>{t(`orgSensors.reason.${s.reason}`)}</small>}
      </td>
      <td>{s.share_30d != null ? `${formatNumber(Math.floor(100 * s.share_30d), lang, 0)} %` : '–'}</td>
    </tr>
  );
}

function Card({ station, chosen, alertsShown, now }: { station: Station; chosen: boolean; alertsShown: boolean; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const nameOf = useNameOf();
  const [open, setOpen] = useState(false);
  const lack = lacking(station);
  const alerts = alertsShown ? station.series.flatMap((s) => s.alerts) : [];
  const count = station.series.length;
  return (
    <li id={`station-${station.entity_id}`} data-chosen={chosen || undefined}>
      <div className={css.head}>
        <StateIcon state={MARK[station.state]} size={22} label={t(`orgSensors.state.${station.state}`)} />
        <div>
          <h3>
            <Link to={`/entities/${station.entity_id}`}>{placeName(station.name, t)}</Link>
          </h3>
          <p>
            <b>{t(`orgSensors.state.${station.state}`)}</b>: {t(`orgSensors.means.${station.state}`)}.{' '}
            {station.silent_since
              ? t('orgSensors.since', {
                  time: formatTime(station.silent_since, lang),
                  long: formatDuration(ageSeconds(station.silent_since, now), lang),
                })
              : station.last_ts
                ? t('orgSensors.last', { age: formatAge(ageSeconds(station.last_ts, now), lang) })
                : t('orgSensors.never')}
          </p>
        </div>
      </div>
      {station.state === 'partly' && lack.length > 0 && (
        <p className={css.line}>
          {t('orgSensors.missing', {
            count: lack.length,
            n: formatNumber(lack.length, lang),
            of: formatNumber(count, lang),
            names: [...new Set(lack.map(nameOf))].join(', '),
          })}
        </p>
      )}
      {alerts.length > 0 && (
        <>
          <p className={css.line}>{t('orgSensors.alerts')}</p>
          <ul className={css.alerts}>
            {alerts.map((a) => (
              <li key={a.alert_id}>{t('orgSensors.alertSince', { title: a.title, time: formatTime(a.opened_at, lang) })}</li>
            ))}
          </ul>
        </>
      )}
      <Owners station={station} />
      <details className={css.more} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>{t('orgSensors.details', { count, n: formatNumber(count, lang) })}</summary>
        {open && <Table station={station} now={now} />}
      </details>
    </li>
  );
}

/** One that works or rests: a line, which opens to the same as the card of one that needs a look. */
function Slim({ station, chosen, now }: { station: Station; chosen: boolean; now: number }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <li id={`station-${station.entity_id}`} className={css.slim} data-chosen={chosen || undefined}>
      <details onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          <StateIcon state={MARK[station.state]} size={18} label={t(`orgSensors.state.${station.state}`)} />
          <h3>
            <Link to={`/entities/${station.entity_id}`}>{placeName(station.name, t)}</Link>
          </h3>
          <small>
            <TypeWord type={station.type} />
          </small>
          <small>{station.last_ts ? formatAge(ageSeconds(station.last_ts, now), i18n.language) : t('orgSensors.never')}</small>
        </summary>
        <Owners station={station} />
        {open && <Table station={station} now={now} />}
      </details>
    </li>
  );
}

/** Whose the measurements are; each owner once, however many feeds it has. */
function Owners({ station }: { station: Station }) {
  const { t } = useTranslation();
  const owners = new Map<string, boolean>();
  for (const s of station.sources) {
    const name = shortOwner(s.publisher ?? s.title ?? s.name);
    owners.set(name, (owners.get(name) ?? false) || s.restricted);
  }
  return (
    <p className={css.line}>
      <TypeWord type={station.type} />. {t('orgSensors.owner')}:{' '}
      {[...owners].map(([name, restricted], i) => (
        <span key={name}>
          {i > 0 && ', '}
          {name}
          {restricted && <span className={css.closed}>{t('orgSensors.restricted')}</span>}
        </span>
      ))}
    </p>
  );
}

/** Every measurement of a place; made when it is opened, for a city has over a thousand of them. */
function Table({ station, now }: { station: Station; now: number }) {
  const { t } = useTranslation();
  return (
    <>
      <div className={css.scroll}>
        <table>
          <thead>
            <tr>
              {['what', 'value', 'when', 'how', 'share'].map((c) => (
                <th key={c} scope="col">
                  {t(`orgSensors.${c}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {station.series.map((s) => (
              <Row key={s.series_id} s={s} now={now} />
            ))}
          </tbody>
        </table>
      </div>
      <p className={css.hint}>{t('orgSensors.shareHint')}</p>
    </>
  );
}

function Places({ data }: { data: Found }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow(60_000);
  const [theme] = useTheme();
  const base = useMapBase();
  const org = useOrg();
  const own = useFocus();
  const focus = useMemo(() => (data.area === 'around' ? { ...own, box: org.around, clear: true } : own), [own, org, data.area]);
  const [only, setOnly] = useState<State | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const [words, setWords] = useState('');
  const [what, setWhat] = useState<What | ''>('');
  const kinds = useMemo(() => {
    const n = new Map<What, number>();
    for (const s of data.stations) n.set(whatOf(s), (n.get(whatOf(s)) ?? 0) + 1);
    return [...n].sort((a, b) => b[1] - a[1]);
  }, [data.stations]);
  // of what is looked for; the sentence above the numbers is of all
  const found = useMemo(
    () => inOrder(data.stations, lang).filter((s) => (!what || whatOf(s) === what) && says(words, [placeName(s.name, t), s.river, ...s.series.map((x) => x.quantity_name)])),
    [data.stations, what, words, lang, t],
  );
  const shown = useMemo(() => found.filter((s) => !only || s.state === only), [found, only]);
  const count = (state: State) => found.filter((s) => s.state === state).length;
  const dots: Dot[] = useMemo(
    () =>
      // the last drawn lies on top: what needs a look
      [...shown].reverse().flatMap((s) =>
        s.lon == null || s.lat == null
          ? []
          : [{ id: s.entity_id, lon: s.lon, lat: s.lat, colour: COLOUR[s.state], tip: [placeName(s.name, t), ...(onlyFiles(s) ? notesOf(s, t, lang) : [t(`orgSensors.state.${s.state}`)])] }],
      ),
    [shown, t, lang],
  );
  const pick = useCallback((id: number) => {
    setChosen(id);
    document.getElementById(`station-${id}`)?.scrollIntoView({ block: 'nearest' });
  }, []);
  const { stations: of } = data.totals;
  const look = toLookAt(data.totals);

  if (of === 0) return <p className={css.sum}>{t('orgSensors.none')}</p>;
  return (
    <>
      <p className={css.sum}>
        {look > 0
          ? t('orgSensors.look', { count: look, n: formatNumber(look, lang), of: formatNumber(of, lang) })
          : data.totals.off > 0
            ? t('orgSensors.calm')
            : t('orgSensors.well', { count: of, n: formatNumber(of, lang) })}
      </p>
      {of > MANY && (
        <div className={css.search}>
          <label>
            {t('orgSensors.search')}
            <input type="search" value={words} onChange={(e) => setWords(e.target.value)} />
          </label>
          <label>
            {t('orgSensors.kind')}
            <select value={what} onChange={(e) => setWhat(e.target.value as What | '')}>
              <option value="">{t('orgSensors.all')}</option>
              {kinds.map(([k, n]) => (
                <option key={k} value={k}>
                  {t(`orgSensors.kinds.${k}`)} ({formatNumber(n, lang)})
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      <div className={css.tiles} role="group" aria-label={t('orgSensors.how')}>
        {STATES.map((s) => (
          <button
            key={s}
            type="button"
            aria-pressed={only === s}
            disabled={count(s) === 0 && only !== s}
            onClick={() => setOnly((o) => (o === s ? null : s))}
          >
            <StateIcon state={MARK[s]} size={20} label={t(`orgSensors.state.${s}`)} />
            <b>{formatNumber(count(s), lang)}</b>
            <span>{t(`orgSensors.state.${s}`)}</span>
            <small>{t(`orgSensors.means.${s}`)}</small>
          </button>
        ))}
      </div>
      <div className={css.both}>
        <section aria-label={t('orgSensors.list')}>
          {shown.length === 0 && <p className={css.hint}>{t('orgSensors.nobody')}</p>}
          <ul className={css.list}>
            {shown.map((s) =>
              (s.state === 'works' || s.state === 'off') && !(data.alerts_shown && s.series.some((x) => x.alerts.length > 0)) ? (
                <Slim key={s.entity_id} station={s} chosen={s.entity_id === chosen} now={now} />
              ) : (
                <Card key={s.entity_id} station={s} chosen={s.entity_id === chosen} alertsShown={data.alerts_shown} now={now} />
              ),
            )}
          </ul>
        </section>
        <div className={css.map}>
          <LeafletMap
            inPage
            base={base.data}
            dots={dots}
            cells={NONE}
            cellDeg={0.05}
            selected={chosen}
            basemap="muted"
            dark={theme === 'dark'}
            onPick={pick}
            label={t('orgSensors.mapOf')}
            focus={focus}
          />
        </div>
      </div>
      <p className={css.hint}>{t('orgSensors.at', { time: formatTime(data.at, lang) })}</p>
      <Attribution credits={data.attribution} />
    </>
  );
}

export function Sensors() {
  const { t } = useTranslation();
  const org = useOrg();
  const [area, setArea] = useState<'own' | 'around'>('own');
  const sensors = useOrgSensors(org.slug, area);
  return (
    <>
      <p className={page.lead}>{t('orgSensors.lead')}</p>
      {org.neighbours.length > 0 && (
        <div className={css.bar}>
          <div className={css.choice} role="group" aria-label={t('orgSensors.area')}>
            {(['own', 'around'] as const).map((a) => (
              <button key={a} type="button" aria-pressed={area === a} onClick={() => setArea(a)}>
                {t(`orgSensors.${a}`)}
              </button>
            ))}
          </div>
        </div>
      )}
      <Answer query={sensors}>{(data) => <Places key={area} data={data} />}</Answer>
    </>
  );
}
