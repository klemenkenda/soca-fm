// Numbers and times as people read them. Display is in Slovenian time; the API speaks UTC.
const LOCALES: Record<string, string> = { sl: 'sl-SI', en: 'en-GB' };
export const ZONE = 'Europe/Ljubljana';

export function locale(lang: string): string {
  return LOCALES[lang] ?? 'en-GB';
}

// To make a format takes far longer than to use one, and pages that play write the same few many times a second.
const dates = new Map<string, Intl.DateTimeFormat>();
/** A format of dates, made once for each language and set of options. */
export function dateFormat(lang: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = lang + JSON.stringify(options);
  let made = dates.get(key);
  if (!made) dates.set(key, (made = new Intl.DateTimeFormat(locale(lang), options)));
  return made;
}
const numbers = new Map<string, Intl.NumberFormat>();

/** A number as people read it; a dash for what is no number: "NaN" is never shown. */
export function formatNumber(value: number, lang: string, maxDigits = 2): string {
  if (!Number.isFinite(value)) return '–';
  const key = `${lang}${maxDigits}`;
  let made = numbers.get(key);
  if (!made) numbers.set(key, (made = new Intl.NumberFormat(locale(lang), { maximumFractionDigits: maxDigits })));
  return made.format(value);
}

/** An instant, shown in Slovenian time whatever the zone of the browser. */
export function formatTime(instant: string | number | Date, lang: string): string {
  return new Intl.DateTimeFormat(locale(lang), { dateStyle: 'medium', timeStyle: 'short', timeZone: ZONE }).format(
    new Date(instant),
  );
}

/** A time in the coming days, short: "Tue 14:00". */
export function formatSoon(instant: string, lang: string): string {
  return new Intl.DateTimeFormat(locale(lang), { weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: ZONE }).format(
    new Date(instant),
  );
}

/** A clock on the wall: the time with seconds and the day with its name, in Slovenian time. */
export function formatClock(now: number, lang: string): { time: string; day: string } {
  const say = (how: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(locale(lang), { ...how, timeZone: ZONE }).format(now);
  return {
    time: say({ hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }),
    day: say({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }),
  };
}

/**
 * A daily value's day. The API labels it by the local day and sends it as 00:00 UTC (D-004), so it
 * is read in UTC: read in the browser's zone it would move by a day west of Greenwich.
 */
export function formatDay(instant: string | number | Date, lang: string): string {
  return new Intl.DateTimeFormat(locale(lang), { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(instant));
}

/** The day an instant falls on in Slovenia. */
export function formatLocalDay(instant: string | number | Date, lang: string): string {
  return new Intl.DateTimeFormat(locale(lang), { dateStyle: 'medium', timeZone: ZONE }).format(new Date(instant));
}

/** Seconds between an instant and now; negative for the future. */
export function ageSeconds(instant: string | number | Date, now: number): number {
  return (now - new Date(instant).getTime()) / 1000;
}

/** "5 minutes ago", "pred 5 minutami": the plural forms are the language's own. */
export function formatAge(seconds: number, lang: string): string {
  const format = new Intl.RelativeTimeFormat(locale(lang), { numeric: 'always' });
  const size = Math.abs(seconds);
  // just fetched: "now", not "0 seconds ago"
  if (size < 45) return new Intl.RelativeTimeFormat(locale(lang), { numeric: 'auto' }).format(0, 'second');
  if (size < 90) return format.format(-Math.round(seconds), 'second');
  if (size < 90 * 60) return format.format(-Math.round(seconds / 60), 'minute');
  if (size < 36 * 3600) return format.format(-Math.round(seconds / 3600), 'hour');
  if (size >= 2 * 365.25 * 86400) return format.format(-Math.floor(seconds / 86400 / 365.25), 'year'); // not "1,892 days"
  return format.format(-Math.round(seconds / 86400), 'day');
}

/** "5 hours", "5 ur": how long something lasted. */
export function formatDuration(seconds: number, lang: string): string {
  const size = Math.max(0, seconds);
  const [n, unit] =
    size < 90 * 60 ? [size / 60, 'minute'] : size < 36 * 3600 ? [size / 3600, 'hour'] : [size / 86400, 'day'];
  return new Intl.NumberFormat(locale(lang), {
    style: 'unit',
    unit,
    unitDisplay: 'long',
    maximumFractionDigits: 0,
  }).format(n);
}

/** "45 min", "4 h", "4 h 45 min", "3 dni": how long, short enough to stand in brackets. */
export function formatSpan(seconds: number, lang: string): string {
  const say = (n: number, unit: 'minute' | 'hour' | 'day') =>
    new Intl.NumberFormat(locale(lang), { style: 'unit', unit, unitDisplay: unit === 'day' ? 'long' : 'short', maximumFractionDigits: 0 }).format(n);
  const minutes = Math.round(seconds / 60);
  if (minutes >= 48 * 60) return say(minutes / 1440, 'day');
  const [hours, rest] = [Math.floor(minutes / 60), minutes % 60];
  return [hours > 0 && say(hours, 'hour'), (rest > 0 || hours === 0) && say(rest, 'minute')].filter(Boolean).join(' ');
}

/** Units in braces that are not a plain count: without them a number says nothing. */
const WRITTEN: Record<string, string> = { '{NTU}': 'NTU', 'dB{A}': 'dB(A)', '{CFU}/(100.mL)': 'CFU/100 mL' };

/** Units as the registry writes them (UCUM in plain letters), as people write them. */
export function formatUnit(unit: string | null | undefined): string {
  if (unit && Object.hasOwn(WRITTEN, unit)) return WRITTEN[unit]!;
  if (!unit || unit === '1' || /^\{.*\}$/.test(unit)) return ''; // a ratio or a count has no unit to show
  return unit
    .replace(/\{[^}]*\}/g, '')
    .replace(/^ug\b/, 'µg')
    .replace(/deg\s?C|Cel\b/, '°C')
    .replace(/(?<=[a-zA-Zµ])2/g, '²')
    .replace(/(?<=[a-zA-Zµ])3/g, '³');
}

/** km/h in one m/s: the only place that says it. */
export const KMH = 3.6;
/** A speed in m/s as km/h. */
export const kmh = (ms: number) => ms * KMH;

/**
 * The unit in which a value is shown. The wind is stored in m/s and read in km/h, as in ARSO's warnings; the API and every
 * file stay in m/s. Nothing but the wind has the unit m/s (tests/test_registry.py holds the registry to it); a series that
 * comes in km/h, as of the road stations, stays as it is.
 */
export const shownUnit = <T extends string | null | undefined>(unit: T): T | string => (unit === 'm/s' ? 'km/h' : unit);

/** A value in the unit in which it is shown. */
export const shownValue = (value: number, unit: string | null | undefined): number => (unit === 'm/s' ? kmh(value) : value);
/** A row of values, with its holes; the same row where nothing changes, so that no chart is drawn again. */
export const shownValues = <T extends (number | null)[] | null | undefined>(row: T, unit: string | null | undefined): T =>
  unit === 'm/s' && row ? (row.map((v) => (v == null ? v : kmh(v))) as T) : row;

/** Below this many km/h a decimal is said: 0.4 is no calm, and 3.5 is under a limit of 3.6. */
const SLOW = 5;

/** A stored value as a number to read, without its unit: a speed in whole km/h, the rest with up to `maxDigits` decimals. */
export function formatShown(value: number, unit: string | null | undefined, lang: string, maxDigits = 2): string {
  const v = shownValue(value, unit);
  return formatNumber(v, lang, shownUnit(unit) === 'km/h' ? (Math.abs(v) < SLOW ? 1 : 0) : maxDigits);
}

/** A stored value as people read it, with its unit. */
export const formatValue = (value: number, unit: string | null | undefined, lang: string, maxDigits = 2): string =>
  `${formatShown(value, unit, lang, maxDigits)} ${formatUnit(shownUnit(unit))}`.trim();

/** The instant of a value of a series: a daily value labelled by the local day shows its day only. */
export function formatInstant(instant: string | number | Date, lang: string, timeLabel?: string): string {
  return timeLabel === 'local_day' ? formatDay(instant, lang) : formatTime(instant, lang);
}

/** To when a series has data: a value stamped with a UTC midnight is of a day, a month or a year, and gets no hour. */
export function formatEnd(instant: string, lang: string, timeLabel?: string): string {
  return Date.parse(instant) % 86_400_000 === 0 ? formatDay(instant, lang) : formatInstant(instant, lang, timeLabel);
}

/** "today, 16:20", "yesterday, 18:40", else the day with the time; days as they are in Slovenia. */
export function sayWhen(instant: string | number | Date, lang: string, now: number): string {
  const day = (at: string | number | Date) => new Date(at).toLocaleDateString('en-CA', { timeZone: ZONE });
  const ago = (Date.parse(day(now)) - Date.parse(day(instant))) / 86_400_000;
  if (ago !== 0 && ago !== 1) return formatTime(instant, lang);
  const time = dateFormat(lang, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: ZONE }).format(new Date(instant));
  return `${new Intl.RelativeTimeFormat(lang, { numeric: 'auto' }).format(-ago, 'day')}, ${time}`;
} // prettier-ignore

/** A code of the registry ("monitoring_station") as words, where the locale files have no name for it. */
export function plainCode(code: string): string {
  return code.replace(/_/g, ' ');
}

/** What a series is called: its own name where the registry has one ("Production of hydro plants on the
 * transmission grid"), else the name of its quantity. A quantity alone does not tell apart the series of
 * one place: Slovenia has a dozen of "electric generation". */
export function seriesLabel(series: { name?: string | null }, quantityName: string): string {
  return series.name?.trim() || quantityName;
}

/** The time a chart shows, in seconds: from the first value to the last. Round a single one some hours, or days where
 * the values are daily; the chart library would draw years. */
export function around(first: number, last: number, periodS?: number | null): [number, number] {
  const room = first !== last ? 0 : (periodS ?? 0) >= 86_400 ? 5 * 86_400 : 6 * 3600;
  return [first - room, last + room];
}

/** "15 min", "1 h", "1 d": the period of a series. */
export function formatPeriod(seconds: number | null | undefined): string {
  if (!seconds) return '';
  if (seconds % 86400 === 0) return `${seconds / 86400} d`;
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  if (seconds % 60 === 0) return `${seconds / 60} min`;
  return `${seconds} s`;
}

/**
 * A curve with holes where measurements are missing: where two neighbours are further apart than
 * one and a half steps, an empty point goes between them, so that no line is drawn across.
 * `ts` in seconds; the step is the series' period, else the commonest distance.
 */
export function withGaps(
  ts: number[],
  columns: (number | null)[][],
  stepS?: number | null,
): { ts: number[]; columns: (number | null)[][] } {
  if (ts.length < 3) return { ts, columns };
  let step = stepS ?? 0;
  if (!step) {
    const gaps = ts
      .slice(1)
      .map((t, i) => t - ts[i]!)
      .sort((a, b) => a - b);
    step = gaps[Math.floor(gaps.length / 2)] ?? 0;
  }
  // a bucketed answer is coarser than the series' own period: the data's own step counts then
  const seen =
    ts
      .slice(1)
      .map((t, i) => t - ts[i]!)
      .sort((a, b) => a - b)[Math.floor((ts.length - 1) / 2)] ?? step;
  step = Math.max(step, seen);
  if (step <= 0) return { ts, columns };
  const outTs: number[] = [];
  const out: (number | null)[][] = columns.map(() => []);
  ts.forEach((t, i) => {
    if (i > 0 && t - ts[i - 1]! > step * 1.5) {
      outTs.push(ts[i - 1]! + step);
      out.forEach((column) => column.push(null));
    }
    outTs.push(t);
    out.forEach((column, c) => column.push(columns[c]![i] ?? null));
  });
  return { ts: outTs, columns: out };
}

/** Bytes as a disk or a memory is sold: GB up to a thousand, then TB. */
export function formatBytes(bytes: number, lang: string): string {
  if (bytes >= 1e12) return `${formatNumber(bytes / 1e12, lang, bytes >= 1e13 ? 1 : 2)} TB`;
  if (bytes >= 1e9) return `${formatNumber(bytes / 1e9, lang, bytes >= 1e11 ? 0 : 1)} GB`;
  return `${formatNumber(bytes / 1e6, lang, 0)} MB`;
}

/** RAM, in the units it is sold in: 256 GB are 256 × 2³⁰ bytes, not 275 GB. */
export function formatMemory(bytes: number, lang: string): string {
  const gb = bytes / 2 ** 30;
  if (gb >= 1) return `${formatNumber(gb, lang, gb >= 100 ? 0 : 1)} GB`;
  return `${formatNumber(bytes / 2 ** 20, lang, 0)} MB`;
}

/** A count in few characters: 1.12B, 902.86M, 34.2K (1,12 mrd., 902,86 mio., 34,2 tis. in Slovenian). The
 * suffixes are fixed here rather than left to the browser, which writes "bn" or "mrd" as it likes. */
const COMPACT: Record<string, [number, string][]> = {
  en: [
    [1e9, 'B'],
    [1e6, 'M'],
    [1e3, 'K'],
  ],
  sl: [
    [1e9, '\u00a0mrd.'],
    [1e6, '\u00a0mio.'],
    [1e3, '\u00a0tis.'],
  ],
};
export function formatCompact(value: number, lang: string): string {
  for (const [size, suffix] of COMPACT[lang] ?? COMPACT.en!) {
    // 999,950 rounds to 1,000.0K: such a value takes the next suffix up
    if (Math.abs(value) >= size * 0.99995 && (size < 1e9 || Math.abs(value) >= size * 0.999995)) return `${fixed(value / size, lang, size >= 1e6 ? 2 : 1)}${suffix}`;
  }
  return formatNumber(value, lang, 0);
}

/** Millions always have their two decimals, so that numbers beside each other are alike; thousands only where needed. */
function fixed(value: number, lang: string, digits: number): string {
  return new Intl.NumberFormat(locale(lang), { minimumFractionDigits: digits === 2 ? 2 : 0, maximumFractionDigits: digits }).format(value);
}

/** A count to be read: all its digits up to a million, from there on 1.94M. */
export function formatCount(value: number, lang: string): string {
  return Math.abs(value) >= 1e6 ? formatCompact(value, lang) : formatNumber(value, lang, 0);
}

/** An area given in m², in the unit one can picture: km² for a large lake, ha for a pond, m² for a yard. */
export function formatArea(m2: number, lang: string): string {
  if (m2 >= 1e6) return `${formatNumber(m2 / 1e6, lang, 2)} km²`;
  if (m2 >= 1e3) return `${formatNumber(m2 / 1e4, lang, 1)} ha`;
  return `${formatNumber(m2, lang, 0)} m²`;
}

/**
 * How the time axis of a chart is labelled, from the length of the range it shows (seconds):
 * under two days the time of day says enough; up to twelve days the day comes with it; longer
 * ranges show days, then months. Daily values labelled by the local day never show a time.
 */
export function axisLabel(spanS: number, localDay: boolean): Intl.DateTimeFormatOptions {
  if (spanS < 2 * 86400 && !localDay) return { hour: '2-digit', minute: '2-digit' };
  if (spanS < 12 * 86400 && !localDay) return { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' };
  if (spanS < 300 * 86400) return { day: 'numeric', month: 'short' };
  return { month: 'short', year: 'numeric' };
}
