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
