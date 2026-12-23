// This storm against all others: how long each lasted and how strong its strongest gust was. A click or a key takes another.
import { useMemo, type KeyboardEvent, type MouseEvent } from 'react';

import { useWidth } from '../buoy/parts';
import { useWords } from '../radiation/words';
import css from './burja.module.css';
import { standing, type Storm } from './data';
import { kmh } from './wind';

const [LEFT, RIGHT, TOP, HIGH] = [44, 14, 24, 250];

export function All({ storms, start, onChoose }: { storms: readonly Storm[]; start: string; onChoose: (start: string) => void }) {
  const { t, num, date } = useWords();
  const { ref, width } = useWidth();
  const long = Math.ceil(Math.max(...storms.map((s) => s.hours)) / 12) * 12;
  const x = (h: number) => LEFT + (h / long) * (width - LEFT - RIGHT);
  const y = (v: number) => TOP + (1 - (v - 70) / 90) * (HIGH - TOP);
  const i = Math.max(0, storms.findIndex((s) => s.start === start));
  const here = storms[i]!;
  const { weaker, shorter, others } = standing(here, storms);
  const dots = useMemo(
    () => storms.map((s) => <circle key={s.start} cx={x(s.hours)} cy={y(kmh(s.gust))} r="4.5" className={css.dot} />),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- x follows from what is listed
    [storms, width, long],
  );
  const near = (e: MouseEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const far = (s: Storm) => Math.hypot(x(s.hours) - (e.clientX - box.left), y(kmh(s.gust)) - (e.clientY - box.top));
    const best = storms.reduce((a, b) => (far(b) < far(a) ? b : a));
    if (far(best) < 30) onChoose(best.start);
  };
  const keys = (e: KeyboardEvent) => {
    const to = { ArrowLeft: i - 1, ArrowDown: i - 1, ArrowRight: i + 1, ArrowUp: i + 1, Home: 0, End: storms.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onChoose(storms[Math.min(storms.length - 1, Math.max(0, to))]!.start);
  };
  const words = t('burja.all.here', { day: date(Date.parse(here.start)), v: num(kmh(here.gust)), h: num(here.hours, 1) });
  const right = x(here.hours) > width * 0.6;
  return (
    <div className={css.all} ref={ref}>
      <h4>{t('burja.all.title')}</h4>
      <p>{t('burja.all.text', { weaker: num(weaker), shorter: num(shorter), others: num(others) })}</p>
      {width > 0 && (
        <svg width={width} height={HIGH + 40} role="slider" tabIndex={0} aria-label={t('burja.all.label')} aria-valuemin={1} aria-valuemax={storms.length} aria-valuenow={i + 1} aria-valuetext={words} onClick={near} onKeyDown={keys}>
          {[80, 100, 120, 140, 160].map((v) => (
            <g key={v}>
              <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} />
              <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                {v}
              </text>
            </g>
          ))}
          {Array.from({ length: long / 12 + 1 }, (_, k) => k * 12).map((h) => (
            <text key={h} x={x(h)} y={HIGH + 17} textAnchor="middle">
              {h}
            </text>
          ))}
          <text x={LEFT} y={11}>
            {t('burja.all.up')}
          </text>
          <text x={width - RIGHT} y={HIGH + 34} textAnchor="end">
            {t('burja.all.along')}
          </text>
          {dots}
          <circle cx={x(here.hours)} cy={y(kmh(here.gust))} r="7" className={css.here} />
          <text data-here="" x={x(here.hours) + (right ? -12 : 12)} y={y(kmh(here.gust)) + 4} textAnchor={right ? 'end' : 'start'}>
            {width < 600 ? num(kmh(here.gust)) : words}
          </text>
        </svg>
      )}
    </div>
  );
}
