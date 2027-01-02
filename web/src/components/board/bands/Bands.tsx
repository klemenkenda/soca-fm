// The running bands at the foot of a page (the user's wish, 2 January 2027): one of what goes on now, one of what lies
// ahead, ARSO's warnings and what our own forecasts expect, which are told apart in words. They ask for what the board
// asks for, by the same questions, so beside it nothing is loaded twice, and they choose the same events.
import { useMemo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useAlerts, useBoardEvents, useExpected, useMapBase, useMe, useOfficialWarnings, type Alert, type EventItem, type Within } from '../../../api/queries';
import { tell, whereOf } from '../../../eventLine';
import { formatNumber, formatSoon } from '../../../format';
import { placeName } from '../../../placeName';
import { AlertIcon } from '../../alerts/AlertIcon';
import { glyphOf, measuredIn, shapeOf, titleOfAlert } from '../../alerts/kinds';
import { CutIcon } from '../../cuts/CutIcon';
import { useCuts } from '../../cuts/useCuts';
import { useReader } from '../../events/EventPhases';
import { Link } from '../../Link';
import { inBox } from '../../overview/geo';
import { RoadIcon } from '../../roadWeather/RoadIcon';
import { useRoadWeather } from '../../roadWeather/useRoadWeather';
import { Glyph } from '../Glyph';
import { centreOf, isPastIntervention, kindOf, SHOWN_TYPES, type Kind } from '../marks';
import { areaOf, officialOf, type Official } from '../official';
import { OfficialIcon } from '../OfficialIcon';
import css from './bands.module.css';
import { both, grouped, MOST, nowFirst, soonFirst, warnings, type BandItem } from './order';
import { Ticker, type Running } from './Ticker';
import './words';

const HOUR = 3_600_000;
/** So many places of a group are named. */
const NAMED = 3;
/** What lies ahead has longer sentences, so its band runs slower (letters a second, see `Ticker`). */
const AHEAD_SPEED = 2.8;

interface Said extends BandItem {
  to: string;
  icon: ReactNode;
  tag?: 'official' | 'measured' | 'forecast';
  head: string;
  rest?: string;
  when?: string;
}

/** A part of the country: what of it is told, and the pages behind the items. What is given keeps its identity. */
export interface Part {
  municipalities: Within;
  here: (at: { lon?: number | null; lat?: number | null }) => boolean;
  /** whether a warning for a region is one for here */
  region: (o: Official) => boolean;
  alertPage: (a: Alert) => string;
  warningPage: string;
  eventPage: (events: EventItem[]) => string;
}

/** The pages behind the items: those of the situation by the kind of thing and its numbers. */
const pageOf = (kind: 'alert' | 'warning' | 'event', ids: number[]) => `/situation?${kind}=${ids.join(',')}`;
const LIST = '/alerts';
/** Alerts that are told together. The limits of gusts for an area and for a single place say the same. */
const groupOf = (a: Alert) => `${glyphOf(a)}|${a.level}|${glyphOf(a) === 'wind' ? '' : a.label}`;

const sum = (names: string[], more: (n: string) => string, lang: string): string => {
  const all = [...new Set(names.filter(Boolean))];
  return [...all.slice(0, NAMED), ...(all.length > NAMED ? [more(formatNumber(all.length - NAMED, lang))] : [])].join(', ');
};

/** What the two bands say. */
function useSaid(part?: Part) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const reader = useReader();
  const now = Math.floor(reader.now / 60_000) * 60_000;
  const quarter = Math.floor(now / (HOUR / 4)) * (HOUR / 4);
  const base = useMapBase();
  const alerts = useAlerts(['hazard'], lang, true, part?.municipalities);
  const expected = useExpected(lang, part?.municipalities);
  const areas = useOfficialWarnings(new Date(quarter).toISOString(), part?.municipalities);
  const events = useBoardEvents(SHOWN_TYPES, new Date(quarter - 24 * HOUR).toISOString(), part?.municipalities);
  const centres = useMemo(() => new Map((base.data?.municipalities ?? []).map((m) => [m.entity_id, centreOf(m.geometry)])), [base.data]);
  const power = useCuts({ centres, municipality: part?.municipalities });
  const road = useRoadWeather(true, part?.municipalities);

  const here = (at: { lon?: number | null; lat?: number | null }) => at.lon != null && at.lat != null && inBox(at.lon, at.lat) && (!part || part.here(at));
  const alertPage = part?.alertPage ?? ((a: Alert) => pageOf('alert', [a.alert_id]));
  const eventPage = part?.eventPage ?? ((list: EventItem[]) => pageOf('event', list.map((e) => e.event_id)));
  const number = (n: number) => formatNumber(n, lang);
  const more = (n: string) => t('bands.more', { n });
  const amount = (a: Alert, v: number) => measuredIn(a, lang, v < 100 ? 1 : 0)(v);
  // the wind drops between two gusts while the alert goes on: the strongest gust is what it is about
  const value = (a: Alert) => (glyphOf(a) === 'wind' && a.peak_value != null ? t('board.gusts', { value: amount(a, a.peak_value) }) : a.last_value == null ? '' : amount(a, a.last_value));
  const placeOf = (a: Alert) => (a.place ? placeName(a.place, t) : titleOfAlert(a, t));
  const levelOf = (a: Alert) => (a.level === 'alarm' ? 3 : 2);
  /** What a group of alerts says: that something happens, not the name of the limit. */
  const headOf = (a: Alert) => {
    if (glyphOf(a) === 'wind') return t(a.level === 'alarm' ? 'bands.gusts.alarm' : 'bands.gusts.warning');
    return a.label ? t(`bands.above.${a.label}`, { defaultValue: t('bands.aboveLimit', { label: a.label }) }) : t(`alertKind.${glyphOf(a)}`);
  };
  const first = (list: EventItem[]) => list[0]!;

  const ofAlerts = (list: Alert[]): Said[] =>
    grouped(list, groupOf).map((group): Said => {
      const a = group[0]!;
      const wind = glyphOf(a) === 'wind';
      const many = group.length > 1;
      const next = a.expected;
      return {
        key: `${next ? 'x' : 'a'}${many ? `|${groupOf(a)}` : a.alert_id}`,
        level: levelOf(a),
        at: Date.parse(next ? next.from : a.opened_at),
        to: many ? LIST : alertPage(a),
        icon: <AlertIcon shape={shapeOf(a)} glyph={glyphOf(a)} level={a.level} expected={!!next} />,
        tag: next ? 'forecast' : 'measured',
        head: many ? t('bands.count', { name: headOf(a), n: number(group.length) }) : placeOf(a),
        rest: many
          ? sum(group.map((x) => `${placeOf(x)} ${next ? '' : wind && x.peak_value != null ? amount(x, x.peak_value) : value(x)}`.trim()), more, lang)
          : next
            ? t('bands.over', { threshold: a.threshold == null ? '' : amount(a, a.threshold), label: a.label ?? '', p: formatNumber(100 * next.probability, lang, 0) })
            : [value(a), !wind && a.label].filter(Boolean).join(', '), // whose limit a gust has passed is said on the page of the alert
        when: next ? t('bands.from', { time: formatSoon(next.from, lang) }) : t('bands.since', { time: formatSoon(a.opened_at, lang) }),
      };
    });

  const ofOfficial = (list: Official[]): Said[] =>
    warnings(list).map(({ first: o, all, start, end }): Said => ({
      key: `o${o.hazard}|${o.severity}|${o.announced}`,
      level: o.severity,
      at: Date.parse(start),
      to: part?.warningPage ?? pageOf('warning', all.map((x) => x.id)),
      icon: <OfficialIcon {...o} />,
      tag: 'official',
      head: t('arso.by', { what: t(`arso.kind.${o.hazard}`) }),
      rest: [t(`arso.severity.${o.severity}`), sum(all.map((x) => areaOf(x, lang)), more, lang)].filter(Boolean).join(': '),
      when: o.announced ? t('bands.from', { time: formatSoon(start, lang) }) : end ? t('bands.until', { time: formatSoon(end, lang) }) : undefined,
    }));

  const ofEvents = (list: { e: EventItem; kind: Kind }[]): Said[] =>
    grouped(list, (x) => x.kind).map((group): Said => {
      const { e, kind } = group[0]!;
      const told = tell(e, reader);
      const magnitude = Math.max(...group.map((x) => x.e.magnitude ?? 0));
      const many = group.length > 1;
      return {
        key: many ? `e${kind}` : `e${e.event_id}`,
        level: kind === 'quake' && magnitude >= 4 ? 2 : 1,
        at: Date.parse(e.t_start),
        to: eventPage(group.map((x) => x.e)),
        icon: <Glyph of={kind} magnitude={magnitude} />,
        head: many ? t('bands.count', { name: reader.nameOf(e.type), n: number(group.length) }) : told.name,
        rest: many ? sum(group.map((x) => whereOf(x.e, reader)), more, lang) : told.where,
        when: told.when,
      };
    });

  const ofCuts = (list: EventItem[], planned: boolean): Said[] => {
    if (list.length === 0) return [];
    const towns = sum(list.map((e) => whereOf(e, reader).split(',')[0]!), more, lang);
    return [
      {
        key: planned ? 'planned' : 'unplanned',
        level: planned ? 0 : 1,
        at: Math.max(...list.map((e) => Date.parse(e.t_start))),
        to: eventPage(list),
        icon: <CutIcon state={planned ? 'planned' : 'unplanned'} />,
        head: planned ? t('bands.planned', { n: number(list.length) }) : list.length > 1 ? t('bands.count', { name: reader.nameOf(first(list).type), n: number(list.length) }) : reader.nameOf(first(list).type),
        rest: towns,
        when: list.length > 1 ? undefined : tell(first(list), reader).when,
      },
    ];
  };

  const official = officialOf(areas.data, now).filter((o) => !part || part.region(o));
  // as on the board: an accident or a closure that is over and an intervention of more than six hours ago are gone
  const shown = (events.data?.items ?? []).flatMap((e) => {
    const kind = kindOf(e);
    const at = e.lon != null && e.lat != null ? [e.lon, e.lat] : centres.get(e.entity_id ?? 0);
    if (!kind || !at || !here({ lon: at[0], lat: at[1] }) || isPastIntervention(e, now)) return [];
    const over = e.attrs.open === false || (e.t_end != null && Date.parse(e.t_end) < now);
    return over && (kind === 'crash' || kind === 'closure') ? [] : [{ e, kind }];
  });
  const cuts = (planned: boolean) => power.cuts.filter((c) => c.state === (planned ? 'planned' : 'unplanned') && here(c)).map((c) => c.e);
  const roads = grouped(road.points.filter(here), () => 'road').map((group): Said => {
    const told = tell(group[0]!.e, reader);
    return {
      key: group.length > 1 ? 'road' : `w${group[0]!.id}`,
      level: 0,
      at: Date.parse(group[0]!.e.t_start),
      to: eventPage(group.map((p) => p.e)),
      icon: <RoadIcon kind={group[0]!.kind} />,
      head: group.length > 1 ? t('bands.count', { name: reader.nameOf('weather_condition'), n: number(group.length) }) : told.name,
      rest: sum(group.map((p) => whereOf(p.e, reader)), more, lang),
      when: group.length > 1 ? undefined : told.when,
    };
  });

  const queries = [alerts, expected, areas, events];
  return {
    now: [
      ...ofAlerts((alerts.data?.items ?? []).filter((a) => a.level !== 'info' && (!part || here(a)))),
      ...ofOfficial(official.filter((o) => !o.announced)),
      ...ofEvents(shown),
      ...ofCuts(cuts(false), false),
      ...ofCuts(cuts(true), true),
      ...roads,
    ].sort(nowFirst),
    ahead: [...ofOfficial(official.filter((o) => o.announced)), ...ofAlerts((expected.data?.items ?? []).filter((a) => a.expected && (!part || here(a))))].sort(soonFirst),
    loading: queries.some((q) => q.isPending),
    failed: queries.some((q) => q.isError),
  };
}

const drawn = ({ key, to, icon, tag, head, rest, when }: Said, tagWord: string | undefined): Running => ({
  key,
  show: (copy) => (
    <Link to={to} className={css.item} tabIndex={copy ? -1 : undefined}>
      <span className={css.icon}>{icon}</span>
      {tag && (
        <span className={css.tag} data-of={tag}>
          {tagWord}
        </span>
      )}
      <b>{head}</b>
      {rest && <span>{rest}</span>}
      {when && <small>{when}</small>}
    </Link>
  ),
});

/** `one`: a narrow screen has room for a single band, with the most serious of both. */
export function Bands({ one = false, part }: { one?: boolean; part?: Part }) {
  const { t, i18n } = useTranslation();
  const guest = useMe().data?.anonymous;
  const { now, ahead, loading, failed } = useSaid(part);
  const few = (list: Said[]): Running[] => [
    ...list.slice(0, MOST).map((x) => drawn(x, x.tag && t(`bands.tag.${x.tag}`))),
    ...(list.length > MOST
      ? [{ key: 'rest', show: (copy: boolean) => <Link to={LIST} className={css.item} tabIndex={copy ? -1 : undefined}>{t('bands.rest', { n: formatNumber(list.length - MOST, i18n.language) })}</Link> }]
      : []),
  ]; // prettier-ignore
  // that nothing goes on is said only when all of it is known
  const none = (words: string) => t(loading ? 'state.loading' : failed ? 'bands.failed' : words);
  return (
    <div className={css.bands} role="group" aria-label={t('bands.label')} data-bands>
      {one ? (
        <Ticker label={t('bands.both')} short={t('bands.short')} items={few(both(now, ahead))} none={none(guest ? 'bands.noneGuest' : 'bands.noneBoth')} />
      ) : (
        <>
          <Ticker label={t('bands.now')} items={few(now)} none={none(guest ? 'bands.noneGuest' : 'bands.none')} />
          <Ticker label={t('bands.ahead')} speed={AHEAD_SPEED} items={few(ahead)} none={none('bands.noneAhead')} />
        </>
      )}
    </div>
  );
}
