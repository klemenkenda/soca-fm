// The summers since 2018: how the price lies over the hours of a day, and how much the other sources rise in the evening.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { line, Plot, Table } from '../buoy/parts';
import lake from '../lake/lake.module.css';
import { usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { useWords } from '../radiation/words';
import { steps, turns, useYears, type Year } from './data';
import css from './sun.module.css';

const [LEFT, RIGHT, UP, DOWN, HIGH] = [50, 14, 14, 28, 290];
const hourName = (h: number) => `${String(h).padStart(2, '0')}:00`;

export function Prices() {
  const { t } = useWords();
  const query = useYears();
  return (
    <Answer query={query}>
      {(d) => {
        const some = d.years.filter((y) => turns(y.price));
        return some.length > 0 ? (
          <>
            <Shapes years={some} />
            <p className={css.credit}>{t('sunPrice.priceCredit')}</p>
            <Attribution credits={d.attribution} />
          </>
        ) : (
          <p>{t('sunPrice.none')}</p>
        );
      }}
    </Answer>
  );
}

function Shapes({ years }: { years: Year[] }) {
  const { t, num } = useWords();
  const end = years.length - 1;
  const player = usePlayer(end, 1.2, end);
  const chosen = years[Math.round(player.time)]!;
  const turn = turns(chosen.price)!;
  const most = Math.max(...years.flatMap((y) => y.price.map((v) => v ?? 0))) * 1.04;
  const y = (v: number) => UP + (1 - v / most) * (HIGH - UP - DOWN);
  return (
    <>
      <p className={css.result}>{t('sunPrice.shape', { year: chosen.year, noon: hourName(turn.noon), low: num(chosen.price[turn.noon]!), evening: hourName(turn.evening), high: num(chosen.price[turn.evening]!) })}</p>
      <Plot
        height={HIGH} n={24} left={LEFT} right={RIGHT} label={t('sunPrice.shapeTitle')}
        read={(h) => <p className={lake.read}>{h === null ? t('sunPrice.shapeTitle') : t('sunPrice.shapeAt', { hour: hourName(h), year: chosen.year, v: num(chosen.price[h]!) })}</p>}
      >
        {(width, at) => {
          const x = (h: number) => LEFT + ((h + 0.5) / 24) * (width - LEFT - RIGHT);
          return (
            <g className={css.chart}>
              {steps(0, most).map((v) => (
                <g key={v}>
                  <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} data-zero={v === 100 || undefined} />
                  <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">{t('sunPrice.percent', { v: num(v) })}</text>
                </g>
              ))}
              {at !== null && <path d={`M${x(at)} ${UP}V${HIGH - DOWN}`} className={css.rule} data-zero="" />}
              {years.map((s) => s !== chosen && <path key={s.year} d={line(s.price.map((v, h) => (v === null ? null : [x(h), y(v)])))} className={css.faint} />)}
              <path d={line(chosen.price.map((v, h) => (v === null ? null : [x(h), y(v)])))} className={css.bold} />
              {[turn.noon, turn.evening].map((h) => (
                <circle key={h} cx={x(h)} cy={y(chosen.price[h]!)} r="5" className={css.dot} />
              ))}
              <text x={x(23)} y={y(100) + 30} textAnchor="end" className={css.halo}>{t('sunPrice.mean')}</text>
              {at !== null && <circle cx={x(at)} cy={y(chosen.price[at]!)} r="4" className={css.dot} />}
              {[0, 6, 12, 18, 23].map((h) => <text key={h} x={x(h)} y={HIGH - 8} textAnchor="middle">{hourName(h)}</text>)}
            </g>
          );
        }}
      </Plot>
      <div className={css.years}>
        <button type="button" className={shared.play} onClick={player.toggle}>{t(player.playing ? 'lake.pause' : 'lake.play')}</button>
        <label>
          {t('sunPrice.year')} <b>{chosen.year}</b>
          <input type="range" min={0} max={end} step={1} value={Math.round(player.time)} aria-valuetext={String(chosen.year)} onChange={(e) => player.choose(Number(e.target.value))} />
        </label>
      </div>
      <p className={css.credit}>{t('sunPrice.shapeNote')}{!chosen.over && ` ${t('sunPrice.running', { year: chosen.year })}`}</p>
      <Table head={[t('sunPrice.hour'), ...years.map((s) => String(s.year))]} rows={Array.from({ length: 24 }, (_, h) => [hourName(h), ...years.map((s) => num(s.price[h]!))])} />
    </>
  ); // prettier-ignore
}

export function Evenings() {
  const { t, num } = useWords();
  const query = useYears();
  return (
    <Answer query={query}>
      {(d) =>
        d.years.length > 0 ? (
          <>
            <p className={css.result}>{t('sunPrice.rise', { first: d.years[0]!.year, a: num(d.years[0]!.evening.middle), last: d.years.at(-1)!.year, b: num(d.years.at(-1)!.evening.middle) })}</p>
            <Rises years={d.years} />
            <p className={css.credit}>{t('sunPrice.riseNote')} {t('sunPrice.riseSun')}{d.left_out > 0 && ` ${t('sunPrice.leftOut', { count: d.left_out })}`}</p>
            <Table
              head={[t('sunPrice.year'), t('sunPrice.middle'), t('sunPrice.lowest'), t('sunPrice.highest'), t('sunPrice.days')]}
              rows={d.years.map((y) => [`${y.year}${y.over ? '' : ` (${t('sunPrice.unfinished')})`}`, num(y.evening.middle), num(y.evening.low), num(y.evening.high), y.evening.days])}
            />
            <Attribution credits={d.attribution} />
          </>
        ) : (
          <p>{t('sunPrice.none')}</p>
        )
      }
    </Answer>
  ); // prettier-ignore
}

function Rises({ years }: { years: Year[] }) {
  const { t, num } = useWords();
  const [most] = useMemo(() => [Math.max(...years.map((y) => y.evening.high)) * 1.06], [years]);
  const [shown] = useState(() => new Set([0, years.length - 1]));
  const y = (v: number) => UP + (1 - v / most) * (HIGH - UP - DOWN);
  return (
    <Plot
      height={HIGH} n={years.length} left={LEFT} right={RIGHT} label={t('sunPrice.riseTitle')}
      read={(i) => <p className={lake.read}>{i === null ? t('sunPrice.riseTitle') : t('sunPrice.riseAt', { year: years[i]!.year, v: num(years[i]!.evening.middle), low: num(years[i]!.evening.low), high: num(years[i]!.evening.high) })}</p>}
    >
      {(width, at) => {
        const step = (width - LEFT - RIGHT) / years.length;
        const x = (i: number) => LEFT + (i + 0.5) * step;
        const every = Math.max(1, Math.ceil(42 / step));
        return (
          <g className={css.chart}>
            {steps(0, most).map((v) => (
              <g key={v}>
                <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} data-zero={v === 0 || undefined} />
                <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">{num(v)}</text>
              </g>
            ))}
            {years.map(({ year, evening: e, over }, i) => (
              <g key={year}>
                <rect x={x(i) - Math.min(13, step * 0.3)} width={Math.min(26, step * 0.6)} y={y(e.high)} height={y(e.low) - y(e.high)} rx="4" className={css.span} data-on={i === at || undefined} strokeDasharray={over ? undefined : '4 3'} />
                <circle cx={x(i)} cy={y(e.middle)} r="6" className={css.dot} />
                {(shown.has(i) || i === at) && <text x={x(i)} y={y(e.high) - 6} textAnchor="middle" className={css.value}>{num(e.middle)}</text>}
                {(years.length - 1 - i) % every === 0 && <text x={x(i)} y={HIGH - 8} textAnchor="middle">{year}</text>}
              </g>
            ))}
          </g>
        );
      }}
    </Plot>
  ); // prettier-ignore
}
