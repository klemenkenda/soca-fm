import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { locale } from '../../format';

const ZONE = 'Europe/Ljubljana';
const HOUR = 3_600_000;
// making a format is slow, and these are asked for in every frame of a play: each is made once
const CLOCK = new Intl.DateTimeFormat('en-GB', { timeZone: ZONE, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });

export function useWords() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const formats = useMemo(() => {
    const as = (o: Intl.DateTimeFormatOptions) => {
      const f = new Intl.DateTimeFormat(locale(lang), { timeZone: ZONE, ...o });
      return (ms: number) => f.format(ms);
    };
    const numbers = [0, 1].map((maximumFractionDigits) => new Intl.NumberFormat(locale(lang), { maximumFractionDigits }));
    return {
      num: (v: number, digits: 0 | 1 = 0) => numbers[digits]!.format(v),
      clock: (ms: number) => CLOCK.format(ms),
      date: as({ dateStyle: 'long' }),
      short: as({ day: 'numeric', month: 'short' }),
      month: as({ month: 'short' }),
    };
  }, [lang]);
  return { t, lang, ...formats };
}
/** The hour by the clock in Slovenia, 0 to 24. */
export function hourOf(ms: number): number {
  const [h, m] = CLOCK.format(ms).split(':').map(Number);
  return h! + m! / 60;
}
/** Full hours by the clock, every `every` of them, as hours from the start. */
export function hourMarks(start: number, hours: number, every: number, text: (ms: number) => string) {
  const out = [];
  for (let h = Math.ceil(start / HOUR) - start / HOUR; h <= hours; h++) {
    const ms = start + h * HOUR;
    if (Math.round(hourOf(ms)) % every === 0) out.push({ at: h, text: text(ms) });
  }
  return out;
}
