// One day of the battery: the picture at the transformer station, and under it the price and what the battery did.
import { useState, type PointerEvent } from 'react';

import { Answer } from '../../components/states';
import { Table, useWidth } from '../buoy/parts';
import { usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { useWords } from '../radiation/words';
import css from './battery.module.css';
import { levels, settings, useBatteryDays, useChoice, type Battery, type Day } from './data';
import { Known } from './Known';
import { steps } from './Results';
import { solarSettings, useSun } from './solar';
import { Station } from './Station';

export function DayOf() {
  const { hours, grid } = useChoice();
  const days = useBatteryDays(hours, grid);
  // here, so that the day and the hour stay when another battery is loaded
  const [chosen, setChosen] = useState<string | null>(null);
  const player = usePlayer(24, 2.4, 13);
  return <Known>{(b) => <Answer query={days}>{(d) => <Days battery={b} days={d.days} hours={hours} chosen={chosen} setChosen={setChosen} player={player} />}</Answer>}</Known>;
}

const clock = (h: number) => `${String(h % 24).padStart(2, '0')}:00`;

function Days({ battery, days, hours, chosen, setChosen, player }: {
  battery: Battery;
  days: Day[];
  hours: number;
  chosen: string | null;
  setChosen: (day: string) => void;
  player: ReturnType<typeof usePlayer>;
}) {
  const { t, num, date } = useWords();
  const choice = useChoice();
  const sun = useSun();
  const { size } = sun ? solarSettings(sun.defaults, choice.sun) : settings(battery.defaults, choice);
  const last = days.length - 1;
  // a day without prices is not in the list: the one before it stands
  const i = chosen === null ? last : Math.max(0, days.findLastIndex((d) => d.day <= chosen));
  const day = days[i];
  if (!day) return <p>{t('gridBattery.notYet')}</p>;
  const best = days.reduce((a, d) => (d.income > a.income ? d : a));
  const hour = Math.min(23, Math.floor(player.time));
  const level = levels(day.power, hours, battery.battery.round_trip);
  const now = level[hour]! + (level[hour + 1]! - level[hour]!) * (player.time - hour);
  const kw = ((day.power[hour] ?? 0) * size) / hours;
  const does = Math.abs(kw) < 0.5 ? 'rests' : kw > 0 ? 'sells' : 'buys';
  const eur = (v: number) => t('gridBattery.eur', { v: num(v) });
  const at = date(Date.parse(`${day.day}T12:00:00Z`));
  return (
    <>
      {sun && <p className={css.note}>{t('gridBattery.solar.dayNote')}</p>}
      <div className={css.days}>
        <button type="button" disabled={i === 0} onClick={() => setChosen(days[i - 1]!.day)}>{t('gridBattery.before')}</button>
        <input type="date" aria-label={t('gridBattery.day')} min={days[0]!.day} max={days[last]!.day} value={day.day} onChange={(e) => e.target.value && setChosen(e.target.value)} />
        <button type="button" disabled={i === last} onClick={() => setChosen(days[i + 1]!.day)}>{t('gridBattery.after')}</button>
        <button type="button" aria-pressed={day === best} onClick={() => setChosen(best.day)}>{t('gridBattery.best')}</button>
      </div>
      <Station time={player.time} day={day.day} level={now} kw={kw} size={size} label={t('gridBattery.picture', { day: at, hour: clock(hour), level: num(100 * now) })} />
      <p className={css.now}>
        <strong>{clock(hour)}–{clock(hour + 1)}</strong>{' '}
        {day.price[hour] === null ? t('gridBattery.noHour') : t(`gridBattery.${does}`, { price: num(day.price[hour]!), kw: num(Math.abs(kw)), level: num(100 * now) })}
      </p>
      <div className={css.play}>
        <button type="button" className={shared.play} onClick={player.toggle}>{t(player.playing ? 'lake.pause' : 'lake.play')}</button>
        <input type="range" aria-label={t('gridBattery.hour')} aria-valuetext={clock(hour)} min={0} max={23} value={hour} onChange={(e) => player.choose(Number(e.target.value))} />
      </div>
      <Course day={day} hour={hour} kwOf={(p) => (p * size) / hours} onHour={player.choose} />
      <p>{t('gridBattery.dayIncome', { day: at, v: eur(day.income * size) })}</p>
      <Table
        head={[t('gridBattery.hour'), t('gridBattery.price'), t('gridBattery.powerKw'), t('gridBattery.levelHead')]}
        rows={day.price.flatMap((p, h) => (p === null ? [] : [[clock(h), num(p, 1), num(((day.power[h] ?? 0) * size) / hours), `${num(100 * level[h + 1]!)} %`]]))}
      />
    </>
  ); // prettier-ignore
}

const [LEFT, RIGHT] = [52, 8];
/** Two charts on one line of hours: the price, and under it the power. Never two scales in one. */
function Course({ day, hour, kwOf, onHour }: { day: Day; hour: number; kwOf: (p: number) => number; onHour: (h: number) => void }) {
  const { t, num } = useWords();
  const { ref, width } = useWidth();
  const each = Math.max(1, width - LEFT - RIGHT) / 24;
  const x = (h: number) => LEFT + h * each;
  const prices = day.price.filter((p) => p !== null);
  const [least, most] = [Math.min(0, ...prices), Math.max(10, ...prices)];
  const top = (v: number) => 24 + ((most - v) / (most - least)) * 116;
  const full = kwOf(1);
  const low = (v: number) => 212 - (v / full) * 38;
  const point = (e: PointerEvent<SVGSVGElement>) => {
    const h = Math.floor((e.clientX - e.currentTarget.getBoundingClientRect().left - LEFT) / each);
    if (h >= 0 && h < 24) onHour(h);
  };
  return (
    <div ref={ref} className={css.course}>
      <svg width={width} height={278} viewBox={`0 0 ${width} 278`} role="img" aria-label={t('gridBattery.courseLabel')} onPointerMove={point} onPointerDown={point}>
        <rect x={x(hour)} y={18} width={each} height={236} className={css.hour} />
        <text x={0} y={12} className={css.title}>{t('gridBattery.price')}</text>
        {steps(least, most, 4).map((v) => (
          <g key={v}>
            <path d={`M${LEFT} ${top(v)}H${width - RIGHT}`} className={css.rule} data-zero={v === 0 || undefined} />
            <text x={LEFT - 7} y={top(v) + 4} textAnchor="end">{num(v)}</text>
          </g>
        ))}
        {day.price.map((p, h) => p !== null && <path key={h} d={`M${x(h) + 0.5} ${top(p)}H${x(h + 1) - 0.5}`} className={css.price} />)}
        <text x={0} y={164} className={css.title}>{t('gridBattery.powerChart')}</text>
        {[1, 0, -1].map((v) => (
          <g key={v}>
            <path d={`M${LEFT} ${low(kwOf(v))}H${width - RIGHT}`} className={css.rule} data-zero={v === 0 || undefined} />
            <text x={LEFT - 7} y={low(kwOf(v)) + 4} textAnchor="end">{num(kwOf(v))}</text>
          </g>
        ))}
        {day.power.map((p, h) => {
          const v = kwOf(p ?? 0);
          return <rect key={h} x={x(h) + 1} y={low(Math.max(0, v))} width={Math.max(1, each - 2)} height={Math.abs(low(v) - low(0))} rx={2} className={css.power} data-does={v > 0 ? 'sells' : 'buys'} />;
        })}
        {[0, 3, 6, 9, 12, 15, 18, 21, 24].filter((h) => width > 420 || h % 6 === 0).map((h) => <text key={h} x={x(h)} y={272} textAnchor={h === 24 ? 'end' : 'middle'}>{h}</text>)}
      </svg>
      <ul className={css.key}>
        <li><i className={css.power} data-does="sells" />{t('gridBattery.sellsKey')}</li>
        <li><i className={css.power} data-does="buys" />{t('gridBattery.buysKey')}</li>
      </ul>
    </div>
  ); // prettier-ignore
}
