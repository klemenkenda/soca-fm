// The board of a situation room (D-090): Slovenia over the whole screen, live warnings and events as icons, and the
// municipalities with the most people at risk, where a warning or high water makes that risk matter (D-129). It is read from afar, so what has to be known is written beside each
// icon: no menu and no key; only the mark, the title, the time and the way to the licences. Whoever has a mouse clicks
// an icon and gets the dashboard with the data behind it (`/situation`). Drawn without background tiles, so it needs
// no other site and owes no credit on the page itself. Radiation comes before everything: a line over the map and the
// largest mark, for as long as it lasts; then ARSO's official warnings, in ARSO's colours, then our own, and
// then those that the forecasts expect, with a broken outline. Another line comes up when something is wrong with the board itself.
import { lazy, Suspense, useCallback, useMemo, useState, type CSSProperties, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { useMapRoads, useMe, useReady, type Alert } from '../api/queries';
import { LoadKey } from '../components/board/LoadKey';
import { ClockFace } from '../components/board/ClockFace';
import { AlertIcon } from '../components/alerts/AlertIcon';
import { glyphOf, shapeOf } from '../components/alerts/kinds';
import css from '../components/board/board.module.css';
import { DemoButton } from '../components/board/demo/DemoButton';
import { Glyph } from '../components/board/Glyph';
import { useLive, type BoardData, type LiveAlert } from '../components/board/live';
import { giveWay, isPastIntervention, place, together, within, type Mark } from '../components/board/marks';
import { areaOf, byArea, freeSpot } from '../components/board/official';
import { OfficialIcon } from '../components/board/OfficialIcon';
import { CutIcon } from '../components/cuts/CutIcon';
import { grouped, type Cut } from '../components/cuts/cuts';
import { roundPeople } from '../components/exposure/choice';
import { COUNTRY, pathOf, type View } from '../components/overview/geo';
import { RoadIcon } from '../components/roadWeather/RoadIcon';
import type { RoadPoint } from '../components/roadWeather/useRoadWeather';
import { dateFormat, formatClock, formatNumber, formatSoon, formatTime, formatUnit } from '../format';
import { useNow } from '../hooks';
import { Mark as Logo } from '../shell/Shell';
import { useWatch } from '../shell/Wall';
import { placeName } from '../placeName';

const units = (n: number) => `calc(var(--u) * ${n})`;

const cutId = (g: { list: Cut[] }) => `c${g.list[0]!.e.event_id}`;
const roadId = (g: RoadPoint[]) => `w${g[0]!.id}`;
const localDay = (at: number) => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Ljubljana' }).format(at);

const Demo = lazy(() => import('../components/board/demo/Demo'));

/** The board on a screen: it watches the connection and the version. Somebody with a mouse may play a busy day of the
 *  past on it (D-165); that is kept nowhere, so a reload shows the live board. */
export function Board() {
  const problem = useWatch();
  const [demo, setDemo] = useState<string | null>(null);
  const end = useCallback(() => setDemo(null), []);
  const picture = <LiveBoard problem={problem} />;
  if (demo)
    return (
      <Suspense fallback={picture}>
        <Demo day={demo} problem={problem} onEnd={end} />
      </Suspense>
    );
  return (
    <>
      {picture}
      {!problem && <DemoButton onStart={setDemo} />}
    </>
  );
}

/** The board as it is now. */
export function LiveBoard({ problem = null }: { problem?: string | null }) {
  const { t, i18n } = useTranslation();
  const me = useMe();
  const roads = useMapRoads();
  const live = useLive(i18n.language);
  const line =
    problem ?? (live.failed || roads.isError ? t('board.incomplete') : me.data?.anonymous ? t('board.loggedOut') : null);
  return <BoardPicture data={live} line={line} clock={<Clock />} linked />;
}

/** What the board draws of `data`, the present or a day of the past. `line`: what is wrong with the board itself.
 *  `linked`: a mark leads to the data behind it, which are those of the present. `part`: a part of the country on a
 *  page with a title of its own: what is seen, the municipality it is about, and those that belong to it. */
export function BoardPicture({ data, line = null, clock, linked = false, part }: {
  data: BoardData;
  line?: string | null;
  clock?: ReactNode;
  linked?: boolean;
  part?: { view: View; own: number; all: ReadonlySet<number> };
}) {
  const view = part?.view ?? COUNTRY;
  const { project, unproject, shows, width, height } = view;
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const roads = useMapRoads();
  const { base, now, alerts, expected, official, events: told, nowAtRisk: risks, centres, municipalityAt, daily, loads, municipalities, power, road, onlyNewest } = data;
  const [chosen, setChosen] = useState<number | null>(null);
  // an accident or a closed road that its source has ended leaves the board, and so does an intervention of the 112
  // after six hours; /situation keeps them for the whole day
  const minute = Math.floor(now / 60_000) * 60_000;
  const events = useMemo(
    () =>
      told.filter(
        (e) => !(e.over && (e.kind === 'crash' || e.kind === 'closure')) && !isPastIntervention(e.event, minute),
      ),
    [told, minute],
  );

  const valueOf = useMemo(
    () => (a: Alert) => {
      const v = a.last_value;
      return v != null ? `${formatNumber(v, lang, v < 100 ? 1 : 0)} ${formatUnit(a.unit)}`.trim() : '';
    },
    [lang],
  );
  const urgent = alerts.filter((a) => a.urgent).map((a) => a.alert);
  const placed = useMemo(
    () => alerts.filter(({ alert: a }) => a.lon != null && a.lat != null && shows(a.lon, a.lat)),
    [alerts, shows],
  );
  /** What the forecasts expect: a mark of its own, or a line beside the warning that is open at the same place. */
  const { coming, joined } = useMemo(() => {
    const at = (a: Alert) => (a.entity_id != null ? `e${a.entity_id}` : `s${a.series_id}`);
    const here = new Map(placed.map(({ alert: a }) => [at(a), a.alert_id]));
    const coming: LiveAlert[] = [];
    const joined = new Map<number, Alert>();
    for (const e of expected) {
      const { alert: a } = e;
      if (a.lon == null || a.lat == null || !shows(a.lon, a.lat)) continue;
      const open = here.get(at(a));
      if (open === undefined) coming.push(e);
      else if (!joined.has(open)) joined.set(open, a); // the soonest
    }
    return { coming, joined };
  }, [expected, placed, shows]);
  const urgentIds = useMemo(
    () => new Set(alerts.filter((a) => a.urgent).map((a) => `a${a.alert.alert_id}`)),
    [alerts],
  );
  /** municipality -> the highest level of an alert in it */
  const alarmed = useMemo(() => {
    const out = new Map<number, string>();
    for (const { alert: a } of placed) {
      const id = municipalityAt(a.lon!, a.lat!)?.entity_id;
      if (id !== undefined && out.get(id) !== 'alarm') out.set(id, a.level);
    }
    return out;
  }, [placed, municipalityAt]);

  const live = useMemo(
    () =>
      together(
        events.map((e) => {
          const [x, y] = project(e.lon, e.lat);
          return { id: e.event.event_id, x, y, kind: e.kind, magnitude: e.event.magnitude, fresh: e.fresh };
        }),
      ),
    [events, project],
  );

  /** Power cuts of now (D-167): one that nobody planned stands among the events; the planned are small and calm. */
  const cuts = useMemo(() => {
    const at = (power?.cuts ?? [])
      .filter((c) => c.state !== 'announced' && shows(c.lon, c.lat))
      .map((c) => {
        const [x, y] = project(c.lon, c.lat);
        const known = Math.max(Date.parse(c.e.t_start), Date.parse(c.e.first_seen));
        return { ...c, x, y, fresh: c.state === 'unplanned' && known > minute - 3_600_000 };
      });
    return (['unplanned', 'planned'] as const).flatMap((s) => grouped(at.filter((c) => c.state === s), s === 'planned' ? 20 : 24));
  }, [power?.cuts, minute, shows, project]);
  /** Weather on the roads: told for each direction, so those of a kind that lie together are one mark. */
  const weather = useMemo(() => {
    const out: RoadPoint[][] = [];
    for (const w of road ?? []) {
      if (!shows(w.lon, w.lat)) continue;
      const [x, y] = project(w.lon, w.lat);
      const near = out.find(([o]) => o!.kind === w.kind && Math.hypot(project(o!.lon, o!.lat)[0] - x, project(o!.lon, o!.lat)[1] - y) < 20);
      if (near) near.push(w);
      else out.push([w]);
    }
    return out;
  }, [road, shows, project]);

  /** ARSO's warnings, an area each; the first of an area is the one it is drawn as */
  const areas = useMemo(() => byArea(official).filter(([o]) => shows(o!.lon, o!.lat)), [official, shows]);

  const marks = useMemo(() => {
    const unplanned = cuts.filter((g) => g.state === 'unplanned');
    const expectedLines = (a: Alert): string[] => {
      const say = {
        threshold: a.threshold != null ? `${formatNumber(a.threshold, lang, 1)} ${formatUnit(a.unit)}`.trim() : '',
        p: formatNumber(100 * a.expected!.probability, lang, 0),
      };
      if (!daily) return [t('board.expected', { ...say, time: formatSoon(a.expected!.from, lang) })];
      const day = dateFormat(lang, { weekday: 'short', timeZone: 'UTC' }).format(new Date(a.expected!.from));
      return [t('board.demo.model_day', { day }), t('board.demo.model_level', say)];
    };
    const forecast = coming.map(({ alert: a }): Mark => {
      const [x, y] = project(a.lon!, a.lat!);
      return { id: `a${a.alert_id}`, x, y, r: 15, rank: 'alert', lines: [a.place ? placeName(a.place, t) : a.title, ...expectedLines(a)] };
    });
    const ours = placed.map(({ alert: a, urgent }): Mark => {
      const [x, y] = project(a.lon!, a.lat!);
      const next = joined.get(a.alert_id);
      const lines = [a.place ? placeName(a.place, t) : a.title, valueOf(a), daily ? t('board.demo.mean') : '', ...(next ? expectedLines(next) : [])].filter(Boolean);
      return { id: `a${a.alert_id}`, x, y, r: urgent ? 28 : 17, rank: 'alert', lines, type: urgent ? 1.5 : 1, must: urgent || a.level === 'alarm' };
    });
    const taken: { x: number; y: number; r: number }[] = [...ours, ...forecast, ...[...live, ...unplanned].map((e) => ({ x: e.x, y: e.y, r: 11 }))];
    const theirs = areas.map((group): Mark => {
      const o = group[0]!;
      const [x, y] = project(o.lon, o.lat);
      const r = o.severity === 3 ? 20 : 15;
      // the middle of an area is nobody's place: the icon moves aside for those that have one
      const at = freeSpot({ x, y }, r, taken, (p) => within(...unproject(p.x, p.y), o.geometry));
      taken.push({ ...at, r });
      const kinds = [...new Set(group.map((g) => t(`arso.kind.${g.hazard}`)))].join(', ');
      const when = o.announced
        ? t('arso.from', { time: formatSoon(o.start, lang) })
        : o.end && t('arso.until', { time: formatSoon(o.end, lang) });
      const lines = [t('arso.by', { what: kinds }), [areaOf(o, lang), when].filter(Boolean).join(', ')];
      const worse = group.filter((g) => g.announced && g.severity > o.severity).sort((a, b) => b.severity - a.severity)[0];
      if (worse) {
        const from = t('arso.from', { time: formatSoon(worse.start, lang) });
        lines.push(`${from}: ${t(`arso.kind.${worse.hazard}`)}, ${t(`arso.severity.${worse.severity}`)}`);
      }
      return { id: `o${o.id}`, ...at, r, rank: 'official', lines };
    });
    const first = (m: Mark) => urgentIds.has(m.id);
    const all: Mark[] = [
      ...ours.filter(first),
      ...theirs,
      ...ours.filter((m) => !first(m)),
      ...forecast,
      ...[...live]
        .sort((a, b) => Number(b.fresh) - Number(a.fresh) || b.ids.length - a.ids.length) // the new ones keep their names
        .map((e): Mark => {
          const name =
            e.kind === 'quake'
              ? t('board.quake', { m: formatNumber(e.magnitude ?? 0, lang, 1) })
              : t(`board.kind.${e.kind}`);
          return { id: `e${e.id}`, x: e.x, y: e.y, r: 11, rank: 'event', lines: [name] };
        }),
      ...unplanned.map((g): Mark => ({ id: cutId(g), x: g.x, y: g.y, r: 11, rank: 'event', lines: [t('cuts.outage')] })),
      ...risks.flatMap(({ risk, degree, row }): Mark[] => {
        const centre = centres.get(row.municipality_id ?? 0);
        if (!centre) return [];
        const [x, y] = project(...centre);
        const line = t(`board.risk.${risk}.${degree}`, { n: formatNumber(roundPeople(row.people!), lang) });
        const lines = [row.municipality ?? '', line];
        return [{ id: `r${risk}-${row.municipality_id}`, x, y, r: 13, rank: 'risk', lines }];
      }),
    ];
    const others = place(all, width, height);
    const calm = [
      ...weather.map((g): Mark => {
        const [x, y] = project(g[0]!.lon, g[0]!.lat);
        return { id: roadId(g), x, y, r: 8, rank: 'calm', lines: g.map((w) => w.line) };
      }),
      ...cuts.filter((g) => g.state === 'planned').map((g): Mark => ({ id: cutId(g), x: g.x, y: g.y, r: 7, rank: 'calm', lines: [t('cuts.cut')] })),
    ];
    return [...others, ...giveWay(calm, others, width, height)];
  }, [placed, coming, joined, urgentIds, areas, live, cuts, weather, risks, centres, valueOf, daily, t, lang, project, unproject, width, height]);

  const riskOf = new Map(risks.map((r) => [`r${r.risk}-${r.row.municipality_id}`, r]));
  const eventOf = new Map(live.map((e) => [`e${e.id}`, e]));
  const cutOf = new Map(cuts.map((g) => [cutId(g), g]));
  const roadOf = new Map(weather.map((g) => [roadId(g), g]));
  const areaOfMark = new Map(areas.map((group) => [`o${group[0]!.id}`, group]));
  const alertOf = new Map([...placed, ...coming].map((a) => [`a${a.alert.alert_id}`, a]));
  /** municipality -> the risk whose icon stands in it */
  const tint = new Map(
    marks.flatMap((m) => {
      const r = riskOf.get(m.id);
      return r ? [[r.row.municipality_id, r.risk] as const] : [];
    }),
  );
  const dataOf = (id: string): string => {
    const alert = alertOf.get(id);
    if (alert) return `/situation?alert=${alert.alert.alert_id}`;
    const area = areaOfMark.get(id);
    if (area) return `/situation?warning=${area.map((o) => o.id).join(',')}`;
    const event = eventOf.get(id);
    if (event) return `/situation?event=${event.ids.join(',')}`;
    const some = cutOf.get(id)?.list.map((c) => c.e.event_id) ?? roadOf.get(id)?.map((w) => w.id);
    if (some) return `/situation?event=${some.join(',')}`;
    const r = riskOf.get(id)!;
    return `/situation?risk=${r.risk}&municipality=${r.row.municipality_id}`;
  };

  // on a page of the portal the frame has the title, and the page is the `main`
  const Frame = part ? 'div' : 'main';
  const first = urgent[0];
  const today = localDay(minute);
  const cutsNow = power?.items.filter((c) => c.state !== 'announced').length ?? 0;
  const cutsToday = power?.items.filter((c) => c.state === 'announced' && localDay(Date.parse(c.e.t_start)) === today).length ?? 0;

  return (
    <Frame className={part ? `${css.board} ${css.part}` : css.board} style={{ '--ratio': width / height, '--units': width, '--thin': 1 / view.zoom } as CSSProperties}>
      {!part && (
        <h1 className={css.title}>
          <Logo />
          {t('board.title')}
        </h1>
      )}
      {clock}
      {(first || line) && (
        <div className={css.banners}>
          {first && (
            <div role="alert">
              <Link to={`/situation?alert=${first.alert_id}`} className={css.urgent} data-level={first.level}>
                <AlertIcon shape="hazard" glyph="radiation" level={first.level} size={56} />
                <span>
                  <b>{t(first.level === 'alarm' ? 'board.radiationAlarm' : 'board.radiationWarning')}</b>
                  {urgent
                    .slice(0, 4)
                    .map((a) => [a.place ? placeName(a.place, t) : a.title, valueOf(a)].filter(Boolean).join(' '))
                    .join(', ')}
                  {urgent.length > 4 && ` ${t('board.more', { n: formatNumber(urgent.length - 4, lang) })}`}
                </span>
              </Link>
            </div>
          )}
          {line && (
            <p className={css.banner} role="alert">
              {line}
            </p>
          )}
        </div>
      )}
      <div className={css.map}>
        <svg viewBox={view.viewBox} aria-hidden="true">
          {base?.country && <path className={css.land} d={pathOf(base.country)} />}
          {base?.municipalities.map((m) => (
            <path
              key={m.entity_id}
              className={css.area}
              data-alert={alarmed.get(m.entity_id)}
              data-load={loads.get(m.entity_id)?.step || undefined}
              data-of={part && (m.entity_id === part.own ? 'own' : part.all.has(m.entity_id) ? undefined : 'other')}
              onClick={part && !part.all.has(m.entity_id) ? undefined : () => setChosen(chosen === m.entity_id ? null : m.entity_id)}
              d={pathOf(m.geometry)}
            />
          ))}
          {/* the mildest first, so that the worst lies on top */}
          {[...areas].reverse().map(([o]) => (
            <path
              key={o!.id}
              className={css.official}
              data-severity={o!.severity}
              data-announced={o!.announced || undefined}
              d={pathOf(o!.geometry)}
            />
          ))}
          {/* over ARSO's areas, whose colour would turn theirs to grey */}
          {base?.municipalities
            .filter((m) => tint.has(m.entity_id))
            .map((m) => (
              <path key={m.entity_id} className={css.atRisk} data-risk={tint.get(m.entity_id)} d={pathOf(m.geometry)} />
            ))}
          {base?.rivers.map((r) => (
            <path key={r.entity_id} className={css.river} d={pathOf(r.geometry)} />
          ))}
          {roads.data?.roads.map((r) => (
            <path key={r.kind} className={css.road} data-kind={r.kind} d={pathOf(r.geometry)} />
          ))}
          {base?.country && <path className={css.edge} d={pathOf(base.country)} />}
        </svg>
        <ul className={css.marks} aria-label={t('board.marks')}>
          {/* the least important first, so that a warning lies on top */}
          {[...marks].reverse().map((m) => {
            const event = eventOf.get(m.id);
            const alert = alertOf.get(m.id);
            const area = areaOfMark.get(m.id);
            const cut = cutOf.get(m.id);
            const onRoad = roadOf.get(m.id);
            const n = event?.ids.length ?? cut?.n ?? area?.length ?? 1;
            const inside = (
              <>
                <span className={css.icon}>
                    {alert ? (
                      <AlertIcon
                        shape={shapeOf(alert.alert)}
                        glyph={glyphOf(alert.alert)}
                        level={alert.alert.level}
                        expected={!!alert.alert.expected}
                      />
                    ) : area ? (
                      <OfficialIcon {...area[0]!} />
                    ) : cut ? (
                      <CutIcon state={cut.state} near={cut.near} />
                    ) : onRoad ? (
                      <RoadIcon kind={onRoad[0]!.kind} />
                    ) : (
                      <Glyph of={event?.kind ?? riskOf.get(m.id)!.risk} magnitude={event?.magnitude} />
                    )}
                    {n > 1 && <b className={css.count}>{formatNumber(n, lang)}</b>}
                  </span>
                  <span className={m.side ? css.name : css.hidden}>
                    {m.lines.map((l, i) => (
                      <span key={l} className={m.short && i > 0 ? css.hidden : undefined}>
                        {l}
                      </span>
                    ))}
                  </span>
              </>
            );
            return (
              <li
                key={m.id}
                className={css.mark}
                data-rank={m.rank}
                data-new={event?.fresh || cut?.list.some((c) => c.fresh) || alert?.fresh || alert?.urgent || area?.some((o) => o.fresh) || undefined}
                data-urgent={alert?.urgent || undefined}
                data-level={alert?.alert.level ?? (area?.[0]!.severity === 3 ? 'alarm' : undefined)}
                data-side={m.side ?? undefined}
                style={{ left: units(m.x), top: units(m.y), '--r': units(m.r) } as CSSProperties}
              >
                {linked ? <Link to={dataOf(m.id)}>{inside}</Link> : <span className={css.still}>{inside}</span>}
              </li>
            );
          })}
        </ul>
      </div>
      <div className={css.corner}>
      <LoadKey
        loads={loads}
        chosen={
          chosen === null
            ? null
            : (loads.get(chosen) ?? { id: chosen, name: municipalities.get(chosen)?.name ?? '', n: 0, rate: null, step: 0 })
        }
      />
      {power?.may && (
        <div>
          <p>{t('cuts.board', { now: formatNumber(cutsNow, lang), today: formatNumber(cutsToday, lang) })}</p>
          <p>{t(power.celje ? 'cuts.missingAdmin' : 'cuts.missing')}</p>
        </div>
      )}
      {onlyNewest !== undefined && <p>{t('overview.onlyNewest', { n: formatNumber(onlyNewest, lang) })}</p>}
      <Link to="/licences">{t('board.licences')}</Link>
      </div>
    </Frame>
  );
}

/** By itself, so that only this is drawn again every second. */
function Clock() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const loaded = useReady().data?.last_loaded; // stays at the last answer when the connection is lost
  return <ClockFace {...formatClock(useNow(1000), lang)} under={loaded && t('board.loaded', { time: formatTime(loaded, lang) })} />;
}
