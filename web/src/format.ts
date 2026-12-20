// Numbers and times as people read them. Display is in Slovenian time; the API speaks UTC.
const LOCALES: Record<string, string> = { sl: 'sl-SI', en: 'en-GB' };
const ZONE = 'Europe/Ljubljana';

export function locale(lang: string): string {
  return LOCALES[lang] ?? 'en-GB';
}

export function formatNumber(value: number, lang: string, maxDigits = 2): string {
  return new Intl.NumberFormat(locale(lang), { maximumFractionDigits: maxDigits }).format(value);
}

/** An instant, shown in Slovenian time whatever the zone of the browser. */
export function formatTime(instant: string | number | Date, lang: string): string {
  return new Intl.DateTimeFormat(locale(lang), { dateStyle: 'medium', timeStyle: 'short', timeZone: ZONE }).format(
    new Date(instant),
  );
}

/**
 * A daily value's day. The API labels it by the local day and sends it as 00:00 UTC (D-004), so it
 * is read in UTC: read in the browser's zone it would move by a day west of Greenwich.
 */
export function formatDay(instant: string | number | Date, lang: string): string {
  return new Intl.DateTimeFormat(locale(lang), { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(instant));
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
  return format.format(-Math.round(seconds / 86400), 'day');
}

/** Units as the registry writes them (UCUM in plain letters), as people write them. */
export function formatUnit(unit: string | null | undefined): string {
  if (!unit || unit === '1' || /^\{.*\}$/.test(unit)) return ''; // a ratio or a count has no unit to show
  return unit
    .replace(/\{[^}]*\}/g, '')
    .replace(/^ug\b/, 'µg')
    .replace(/deg\s?C|Cel\b/, '°C')
    .replace(/(?<=[a-zA-Zµ])2/g, '²')
    .replace(/(?<=[a-zA-Zµ])3/g, '³');
}

/** The instant of a value of a series: a daily value labelled by the local day shows its day only. */
export function formatInstant(instant: string | number | Date, lang: string, timeLabel?: string): string {
  return timeLabel === 'local_day' ? formatDay(instant, lang) : formatTime(instant, lang);
}

/** A code of the registry ("monitoring_station") as words, where the locale files have no name for it. */
export function plainCode(code: string): string {
  return code.replace(/_/g, ' ');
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
    const gaps = ts.slice(1).map((t, i) => t - ts[i]!).sort((a, b) => a - b);
    step = gaps[Math.floor(gaps.length / 2)] ?? 0;
  }
  // a bucketed answer is coarser than the series' own period: the data's own step counts then
  const seen = ts.slice(1).map((t, i) => t - ts[i]!).sort((a, b) => a - b)[Math.floor((ts.length - 1) / 2)] ?? step;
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

/** A count in few characters: 1.2 M, 34 k (1,2 mio, 34 tisoč in Slovenian). */
export function formatCompact(value: number, lang: string): string {
  return new Intl.NumberFormat(locale(lang), { notation: 'compact', maximumFractionDigits: 1 }).format(value);
}
