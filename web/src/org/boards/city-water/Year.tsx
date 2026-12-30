// The usual level of a well through the year, as bands over the years of its archive, and the last days on it. Every day
// can be read with the slider below the picture.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { placeName } from '../../../placeName';
import org from '../../org.module.css';
import { Part } from '../traffic/Traffic';
import frame from '../traffic/traffic.module.css';
import { dayOfYear, nameOfDay, pathOf, type Well } from './data';
import { useMetres } from './useMetres';
import css from './water.module.css';

const [W, H] = [365, 100];
const STEP = 5; // days between two points of the course
const MONTHS = [1, 91, 182, 274, 365];

export function Year({ wells }: { wells: Well[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const metres = useMetres();
  const [chosen, setChosen] = useState<number | null>(null);
  const [day, setDay] = useState<number | null>(null);
  const known = wells.filter((w) => w.usual && w.usual.course.length > 0);
  const well = known.find((w) => w.entity_id === chosen) ?? known[0];
  if (!well?.usual) return null;
  const { course, first, last } = well.usual;
  const levels = [...course.flatMap((c) => c.levels), ...well.days.map((d) => d.value)];
  const [low, high] = [Math.min(...levels), Math.max(...levels)];
  const y = (v: number) => H - (H * (v - low)) / Math.max(1, high - low);
  const line = (i: number) => course.map((c) => ({ x: c.day, y: y(c.levels[i]!) }));
  const band = (a: number, b: number) => `${pathOf(line(a), W)}${pathOf(line(b).reverse(), W).replaceAll('M', 'L')}Z`;
  const days = well.days.map((d) => ({ x: dayOfYear(d.day), y: y(d.value), value: d.value }));
  const at = day ?? days.at(-1)?.x ?? 1;
  const usual = course.filter((c) => Math.abs(c.day - at) < STEP).sort((a, b) => Math.abs(a.day - at) - Math.abs(b.day - at))[0];
  const measured = days.findLast((d) => d.x === at);
  const name = placeName(well.name, t);
  const said = [
    usual ? t('cityWater.year.read', { day: nameOfDay(at, lang), from: metres(usual.levels[3]!), to: metres(usual.levels[1]!), mid: metres(usual.levels[2]!) }) : t('cityWater.year.none', { day: nameOfDay(at, lang) }),
    measured && t('cityWater.year.now', { m: metres(measured.value) }),
  ].filter(Boolean).join(' '); // prettier-ignore
  return (
    <Part title={t('cityWater.year.title')} lead={t('cityWater.year.lead')}>
      {known.length > 1 && (
        <label className={frame.pick}>
          {t('cityWater.year.pick')}{' '}
          <select value={well.entity_id} onChange={(e) => setChosen(Number(e.target.value))}>
            {known.map((w) => (
              <option key={w.entity_id} value={w.entity_id}>
                {placeName(w.name, t)}
              </option>
            ))}
          </select>
        </label>
      )}
      <svg className={css.year} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={t('cityWater.year.label', { name })}>
        <path data-of="most" d={band(0, 4)} />
        <path data-of="half" d={band(1, 3)} />
        <path data-of="mid" d={pathOf(line(2), STEP)} />
        <path data-of="last" d={pathOf(days, 2)} />
        <line x1={at} x2={at} y1={0} y2={H} />
      </svg>
      <input className={css.slider} type="range" min={1} max={365} value={at} aria-label={t('cityWater.year.day')} aria-valuetext={said} onChange={(e) => setDay(Number(e.target.value))} />
      <p className={css.months} aria-hidden="true">
        {MONTHS.map((d) => (
          <span key={d}>{nameOfDay(d, lang)}</span>
        ))}
      </p>
      <p>{said}</p>
      <ul className={css.legend}>
        {(['half', 'most', 'mid', 'last'] as const).map((of) => (
          <li key={of}>
            <i data-of={of} />
            {t(`cityWater.year.${of}`, { n: days.length })}
          </li>
        ))}
      </ul>
      <p className={org.quiet}>{t('cityWater.year.archive', { first, last })}</p>
    </Part>
  );
}
