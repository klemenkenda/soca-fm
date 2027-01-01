// An event as a line for people: what, where, when and for how long, how strong, who says so. The one place that
// knows what the sources write into `attrs`. What a source does not say is left out; that an end is not known is said.
import type { TFunction } from 'i18next';

import type { Schemas } from './api/client';
import { formatNumber, formatSpan, locale } from './format';

export type EventItem = Schemas['Event'];
export type Phase = 'now' | 'coming' | 'over';

export interface Reader {
  t: TFunction;
  lang: string;
  now: number;
  /** The name of a type in the reader's language. */
  nameOf: (type: string) => string;
  /** The name of a municipality by its id, where the page has them. */
  municipality?: (id: number) => string | undefined;
}

export interface Told {
  name: string;
  where: string;
  when: string;
  more: string[];
}

const ZONE = 'Europe/Ljubljana';
const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const LASTING = /^(road_event|reported_accident|congestion|closure|restriction|obstacle|weather_condition|roadworks|grid_outage|power_cut|official_warning|warning_)/;

const text = (v: unknown): string => (typeof v === 'string' ? v.trim() : '');
const join = (...parts: (string | undefined)[]) => [...new Set(parts.filter(Boolean))].join(', ');

const SMALL = new Set(['v', 'na', 'ob', 'za', 'od', 'do', 'in', 'pri', 'pod', 'nad', 'med', 'pred']);

/** Some sources write in capitals: "LESCE PRI ŽEL. POSTAJI" -> "Lesce pri Žel. Postaji". Short words that are no
 * preposition stay: TP, RTP, OŠ. A name said twice ("OSP OSP": the settlement and its street) is said once. */
export function calm(name: string): string {
  const once = name.replace(/^(.+) \1$/u, '$1');
  if (once !== once.toUpperCase() || !/\p{L}{3}/u.test(once)) return once;
  const title = (w: string) => w.charAt(0) + w.slice(1).toLowerCase();
  return once.replace(/(\p{L}+)(\.?)/gu, (all, w: string, dot: string, at: number) =>
    at > 0 && SMALL.has(w.toLowerCase()) ? all.toLowerCase() : w.length > 3 || dot ? title(w) + dot : all,
  );
}

/** A sentence of the source in the middle of a line: "Vzdrževalna dela" -> "vzdrževalna dela"; "TP Lipa" stays. */
const soft = (said: string): string => calm(said).replace(/^\p{Lu}(?=\p{Ll})/u, (c) => c.toLowerCase());

const dayKey = (at: number) => new Intl.DateTimeFormat('en-CA', { timeZone: ZONE }).format(at);
const clock = (at: number, lang: string) =>
  new Intl.DateTimeFormat(locale(lang), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: ZONE }).format(at);

/** "danes", "jutri", "24. dec."; with the year when it is another one. */
export function dayWord(at: number, now: number, lang: string): string {
  const [day, today] = [dayKey(at), dayKey(now)];
  const apart = Math.round((Date.parse(day) - Date.parse(today)) / DAY);
  if (Math.abs(apart) <= 1) return new Intl.RelativeTimeFormat(locale(lang), { numeric: 'auto' }).format(apart, 'day');
  return new Intl.DateTimeFormat(locale(lang), {
    day: 'numeric',
    month: 'short',
    year: day.slice(0, 4) === today.slice(0, 4) ? undefined : 'numeric',
    timeZone: ZONE,
  }).format(at);
}

/** "danes 08:00–12:00 (4 h)", "3. nov. – 20. jan. (78 dni)", "od danes 06:10, konec ni znan"; a moment is one time. */
export function whenOf(e: EventItem, { t, lang, now }: Reader): string {
  const a = Date.parse(e.t_start);
  const b = e.t_end ? Date.parse(e.t_end) : null;
  const point = (at: number) => `${dayWord(at, now, lang)} ${clock(at, lang)}`;
  if (e.attrs.time_precision === 'day') return dayWord(a, now, lang);
  if (b === null || b <= a) {
    if (!LASTING.test(e.type)) return point(a);
    return e.attrs.open === false || b !== null ? point(a) : t('eventLine.noEnd', { from: point(a) });
  }
  const span = formatSpan((b - a) / 1000, lang);
  // still listed though the planned end is past: that end is no longer true
  if (e.attrs.open === true && b < now) return t('eventLine.noEnd', { from: point(a) });
  if (b - a >= 3 * DAY) return `${dayWord(a, now, lang)} – ${dayWord(b, now, lang)} (${span})`;
  return dayKey(a) === dayKey(b) ? `${point(a)}–${clock(b, lang)} (${span})` : `${point(a)} – ${point(b)} (${span})`;
}

/** Where it is, in the source's words. */
export function whereOf(e: EventItem, r: Pick<Reader, 'lang' | 'municipality'>): string {
  const a = e.attrs;
  const near = e.entity_id == null ? undefined : r.municipality?.(e.entity_id);
  if (e.type.startsWith('power_cut')) {
    const places = Array.isArray(a.places) ? a.places.filter((p): p is string => typeof p === 'string') : [];
    const station = calm(text(a.station));
    const area = calm(text(a.town) || text(a.area));
    const named = places.map(calm);
    return join(
      named.some((p) => p.startsWith(area)) ? '' : area,
      ...named.slice(0, 3),
      station && (/^(R?TP\b|T-?\d)/.test(station) ? station : `TP ${station}`),
    );
  }
  if (e.type.startsWith('grid_outage')) return text(a.name);
  if (e.type === 'threshold_exceedance') return text(a.title);
  if (e.type === 'satellite_heat_known') return (r.lang === 'sl' ? '' : text(a.place_en)) || text(a.place);
  const area = r.lang === 'sl' ? text(a.area) : text(a.area_en) || text(a.area);
  const said = calm(text(a.road) || text(a.municipality) || text(a.place) || area || text(a.admin_unit));
  const where = join(said, text(a.road) ? near : undefined) || near || '';
  return where.charAt(0).toUpperCase() + where.slice(1);
}

const WHO: Record<string, string> = {
  arso_potresi: 'ARSO',
  meteoalarm: 'ARSO',
  seismic: 'EMSC',
  entsoe: 'ENTSO-E',
  firms: 'NASA FIRMS',
};

/** The report of the interventions fills up over about a week. */
const REPORTED = 7 * DAY;

function moreOf(e: EventItem, { t, lang, now }: Reader): string[] {
  const a = e.attrs;
  const n = (v: number, digits = 1) => formatNumber(v, lang, digits);
  const root = (code: string) => e.type.startsWith(code);
  const out: string[] = [];
  if (e.type === 'earthquake') {
    if (typeof a.depth_km === 'number') out.push(t('eventLine.depth', { v: n(a.depth_km, 0) }));
    if (a.felt === true) out.push(t('eventLine.felt'));
  } else if (root('warning_') || root('official_warning')) {
    if (e.severity && e.severity <= 3) out.push(t(`arso.severity.${e.severity}`));
  } else if (root('grid_outage')) {
    if (e.magnitude != null) out.push(t('eventLine.megawatts', { v: n(e.magnitude, 0) }));
  } else if (root('satellite_')) {
    // a pixel that is hot, not a report of a fire
    out.push(t(a.heat === 'reflection' ? 'eventLine.reflection' : a.heat ? 'eventLine.factory' : 'eventLine.notFire'));
    if (a.confidence === 'low') out.push(t('eventLine.unsure'));
    out.push(text(a.satellite));
  } else if (root('intervention')) {
    out.push(text(a.subtype_name));
    if (typeof a.units === 'number' && a.units > 0) out.push(t('eventLine.units', { count: a.units }));
    if (a.live === true && now - Date.parse(e.t_start) > REPORTED) out.push(t('eventLine.notReported'));
  } else if (e.type === 'traffic_accident') {
    if (e.severity) out.push(t(`eventLine.accident.${e.severity}`));
  } else if (e.type === 'threshold_exceedance') {
    const gust = a.quantity === 'wind_speed' && a.unit === 'm/s'; // said in km/h, as the alert
    const unit = text(a.unit) && ` ${text(a.unit)}`;
    const say = (v: number) => (gust ? `${n(v * 3.6, 0)} km/h` : `${n(v, 2)}${unit}`);
    if (e.magnitude != null) out.push(t('eventLine.peak', { v: say(e.magnitude) }));
    if (typeof a.threshold === 'number') out.push(t('eventLine.threshold', { v: say(a.threshold) }));
  } else if (LASTING.test(e.type) && !root('power_cut')) {
    if (e.severity) out.push(t(`eventLine.road.${e.severity}`));
    const said = lang === 'sl' ? text(a.text_sl) : text(a.text_en) || text(a.detail) || text(a.text_sl);
    // what the name says already is not said twice: of fog often only "in patches" is left
    out.push((roadWeather(e) === 'fog' ? said.replace(/^(megla, zmanjšana vidljivost|fog, reduced visibility)(, )?/i, '') : said).replace(/\.$/, ''));
  }
  if (a.ended_early === true) out.push(t('eventLine.early'));
  const reason = soft(text(a.reason));
  // the distributor's own word: some list a fault under the planned cuts, which would read as a contradiction
  out.push(text(a.distributor) || (WHO[e.source] ?? ''), reason && root('power_cut') ? t('eventLine.reason', { v: reason }) : reason);
  return out.filter(Boolean);
}

/** A cut that its distributor calls unplanned but that lies ahead: "unplanned" would contradict itself (D-164). */
const unexplained = (e: EventItem, now: number) => e.type === 'power_cut_unplanned' && Date.parse(e.t_start) > now;

export type RoadWeather = 'fog' | 'snow' | 'ice' | 'wind' | 'water';

/** What the weather on a road is, in the words of its operator; null when they do not tell it. Fog is only what they
 * call fog: smoke and dust lessen the view as well. */
export function roadWeather(e: Pick<EventItem, 'type' | 'attrs'>): RoadWeather | null {
  if (e.type !== 'weather_condition') return null;
  const said = `${text(e.attrs.text_sl)} ${text(e.attrs.text_en)}`.toLowerCase();
  if (/megl|\bfog/.test(said)) return 'fog';
  if (/poledic|\bice\b|\bicy\b/.test(said)) return 'ice';
  if (/sneg|snež|zimske razmere|\bsnow/.test(said)) return 'snow';
  if (/veter|vetr|burj|\bwind/.test(said)) return 'wind';
  return /poplavlj|voda na|\bflood|water on/.test(said) ? 'water' : null;
}

/** The words that count the events of a fold. */
export function countedAs(e: EventItem, now: number): 'flashes' | 'planned' | 'unplanned' | 'cuts' {
  if (e.type === 'lightning') return 'flashes';
  if (e.type === 'power_cut_planned') return 'planned';
  return e.type === 'power_cut_unplanned' && !unexplained(e, now) ? 'unplanned' : 'cuts';
}

export function tell(e: EventItem, r: Reader): Told {
  const weather = roadWeather(e);
  const name = weather ? r.t(`eventLine.weather.${weather}`) : r.nameOf(unexplained(e, r.now) ? 'power_cut' : e.type);
  const strength = e.type === 'earthquake' && e.magnitude != null ? ` M ${formatNumber(e.magnitude, r.lang, 1)}` : '';
  return { name: `${name}${strength}`, where: whereOf(e, r), when: whenOf(e, r), more: moreOf(e, r) };
}

/** All of it in one line, for a tooltip. */
export const lineOf = ({ name, where, when, more }: Told): string =>
  [where ? `${name}: ${where}` : name, when, ...more].join(' · ');

/** What a folded line says of its events: from the first start to the last end, and the first few places. */
export function sumOf(events: EventItem[], r: Reader): string {
  const starts = Math.min(...events.map((e) => Date.parse(e.t_start)));
  const ends = events.map((e) => (e.t_end ? Date.parse(e.t_end) : NaN));
  const last = Math.max(...ends);
  const from = clock(starts, r.lang);
  const when =
    events[0]!.type === 'lightning' ? from : Number.isNaN(last) ? r.t('eventLine.noEnd', { from }) : `${from}${dayKey(starts) === dayKey(last) ? '–' : ` – ${dayWord(last, r.now, r.lang)} `}${clock(last, r.lang)}`;
  const areas = [...new Set(events.map((e) => calm(text(e.attrs.town) || text(e.attrs.area))).filter(Boolean))];
  const more = areas.length > 4 ? r.t('eventLine.others', { n: areas.length - 4 }) : '';
  return [when, [areas.slice(0, 4).join(', '), more].filter(Boolean).join(' ')].filter(Boolean).join(' · ');
}

/** One line of a list: an event, or many of a kind folded together. */
export interface Fold {
  key: string;
  events: EventItem[];
  /** All places of one warning that was given out for several areas. */
  places: string[];
  folded: boolean;
}

const MANY = 3;

/** Cuts of one distributor on one day and flashes of one hour are one line that opens; a warning for several areas
 * is one line with all of them. The order stays: a fold stands where its first event stood. `brief`, for a short list:
 * two announced cuts are a fold already, and an outage that nobody planned always has a line of its own. */
export function fold(events: EventItem[], r: Pick<Reader, 'lang' | 'municipality' | 'now'>, brief = false): Fold[] {
  const groups = new Map<string, EventItem[]>();
  const alike = (e: EventItem): string => {
    const start = Date.parse(e.t_start);
    if (brief && countedAs(e, r.now) === 'unplanned') return `${e.event_id}`;
    if (e.type.startsWith('power_cut')) return `${e.type}|${text(e.attrs.distributor)}|${dayKey(start)}`;
    if (e.type === 'lightning') return `lightning|${Math.floor(start / HOUR)}`;
    if (e.type.startsWith('warning_')) return `${e.type}|${e.t_start}|${e.t_end}|${e.severity}`;
    return `${e.event_id}`;
  };
  for (const e of events) {
    const one = groups.get(alike(e));
    if (one) one.push(e);
    else groups.set(alike(e), [e]);
  }
  return [...groups].flatMap(([key, list]): Fold[] => {
    if (list[0]!.type.startsWith('warning_')) {
      return [{ key, events: list, places: [...new Set(list.map((e) => whereOf(e, r)).filter(Boolean))], folded: false }];
    }
    if (list.length >= (brief && list[0]!.type.startsWith('power_cut') ? 2 : MANY)) return [{ key, events: list, places: [], folded: true }];
    return list.map((e) => ({ key: `${e.event_id}`, events: [e], places: [], folded: false }));
  });
}
