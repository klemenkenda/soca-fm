// The vehicles by the hour: today beside the usual workday and the usual day off, on one scale. Every hour can be read by
// the pointer, by touch and by a screen reader.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { formatNumber } from '../../../format';
import type { Direction } from './data';
import css from './traffic.module.css';

const [W, H] = [240, 100];
const HOURS = Array.from({ length: 24 }, (_, h) => h);
type Line = 'work' | 'off' | 'today';
type Values = (number | null | undefined)[];

/** A line through the middles of the hours, broken where a value is missing. */
export function lineOf(values: Values, top: number): string {
  let on = false;
  return values
    .map((v, h) => {
      const joined = on;
      on = v != null;
      return v == null ? '' : `${joined ? 'L' : 'M'}${(h + 0.5) * 10} ${(H - (H * v) / top).toFixed(1)}`;
    })
    .join('');
}

export function Course({ direction, top, label }: { direction: Direction; top: number; label: string }) {
  const { t, i18n } = useTranslation();
  const [chosen, setChosen] = useState<number | null>(null);
  const { today, usual } = direction;
  const all: [Line, Values][] = [['work', usual.work?.means ?? []], ['off', usual.off?.means ?? []], ['today', today]]; // prettier-ignore
  const lines = all.filter(([, values]) => values.some((v) => v != null));
  const says = (h: number) => {
    const of = lines.flatMap(([name, values]) => (values[h] != null ? [t('orgTraffic.course.value', { name: t(`orgTraffic.course.${name}`), n: formatNumber(values[h], i18n.language, 0) })] : []));
    return `${t('orgTraffic.course.hour', { from: h, to: h + 1 })}: ${of.join(', ') || '–'}`;
  };
  const days = { work: usual.work?.days, off: usual.off?.days, today: undefined };
  return (
    <>
      <div className={css.plot} onPointerLeave={() => setChosen(null)}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          {lines.map(([name, values]) => <path key={name} data-line={name} d={lineOf(values, top)} />)}
        </svg>
        <ul aria-label={label}>
          {HOURS.map((h) => (
            <li key={h} data-on={chosen === h || undefined} onPointerEnter={() => setChosen(h)} onPointerDown={() => setChosen(h)}>
              <span className={css.hidden}>{says(h)}</span>
            </li>
          ))}
        </ul>
      </div>
      <p className={css.ends} aria-hidden="true">
        <span>0 h</span>
        <span>12 h</span>
        <span>24 h</span>
      </p>
      <p className={css.read} aria-hidden="true">
        {chosen === null ? t('orgTraffic.course.top', { n: formatNumber(top, i18n.language, 0) }) : says(chosen)}
      </p>
      <p className={css.legend}>
        {lines.map(([name]) => (
          <span key={name} data-line={name}>
            {t(`orgTraffic.course.${name}`)}
            {days[name] !== undefined && ` (${t('orgTraffic.course.days', { count: days[name], n: days[name] })})`}
          </span>
        ))}
      </p>
    </>
  ); // prettier-ignore
}
