// A clock of 24 hours: the blocks outside, the price inside them, and in the middle how much the grid has to bring in.
import { useState, type PointerEvent } from 'react';

import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { Table } from '../buoy/parts';
import { usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { useWords } from '../radiation/words';
import css from './charge.module.css';
import { againstNight, stepOf, useCharge, type Charge, type Code, type Kind } from './data';
import { Pick } from './Pick';

const HOURS = Array.from({ length: 24 }, (_, h) => h);
const [CENTRE, HUB, REACH] = [220, 30, 120];
const at = (r: number, hour: number): [number, number] => {
  const turn = (hour / 12 - 0.5) * Math.PI;
  return [CENTRE + r * Math.cos(turn), CENTRE + r * Math.sin(turn)];
};
/** A piece of a ring from one hour to another. */
function piece(inner: number, outer: number, from: number, to: number): string {
  const gap = 0.03;
  const p = (r: number, h: number) => at(r, h).map((v) => v.toFixed(1)).join(' ');
  const long = to - from > 12 ? 1 : 0;
  return `M${p(outer, from + gap)}A${outer} ${outer} 0 ${long} 1 ${p(outer, to - gap)}L${p(inner, to - gap)}A${inner} ${inner} 0 ${long} 0 ${p(inner, from + gap)}Z`;
}
/** Hours one after another in the same block; the night goes over midnight in one piece. */
function runs(blocks: number[]): { from: number; to: number; block: number }[] {
  const out: { from: number; to: number; block: number }[] = [];
  blocks.forEach((block, h) => {
    const last = out.at(-1);
    if (last?.block === block) last.to = h + 1;
    else out.push({ from: h, to: h + 1, block });
  });
  if (out.length > 1 && out[0]!.block === out.at(-1)!.block) {
    out[0]!.from = out.pop()!.from - 24;
  }
  return out;
}
const clock = (h: number) => `${String(h % 24).padStart(2, '0')}:00`;

export function Clock() {
  const { t } = useWords();
  const query = useCharge();
  return (
    <Answer query={query}>
      {(d) => (
        <>
          <p className={css.verdict}>{t('networkCharge.verdict')}</p>
          {d.years.length > 0 ? <Face charge={d} /> : <p>{t('networkCharge.none')}</p>}
          <Attribution credits={d.attribution} />
        </>
      )}
    </Answer>
  );
}

function Face({ charge }: { charge: Charge }) {
  const { t, num } = useWords();
  const [season, setSeason] = useState<'summer' | 'winter'>('summer');
  const [free, setFree] = useState<'work' | 'off'>('work');
  const [code, setCode] = useState<Code>('2024');
  const [measure, setMeasure] = useState<'grid' | 'use'>('grid');
  const [hour, setHour] = useState(12);
  const end = charge.years.length - 1;
  const player = usePlayer(end, 1.2, end);
  const year = charge.years[Math.round(player.time)]!;
  const kind: Kind = `${season}_${free}`;
  const day = year.days.find((d) => d.kind === kind)!;
  const blocks = charge.rules.find((r) => r.code === code)!.hours[kind]!;
  const values = day[measure];
  const most = Math.max(...charge.years.flatMap((y) => y.days.flatMap((d) => [...d.grid, ...d.use].map((v) => v ?? 0))));
  const reach = (v: number | null) => HUB + (Math.max(0, v ?? 0) / most) * REACH;
  const night = values.slice(0, 5).reduce<number>((a, v) => a + (v ?? 0), 0) / 5;
  const [noon, evening] = [againstNight(values, 10, 14), againstNight(values, 20, 22)];
  const name = (b: number) => (code === 'before' ? t(b === 1 ? 'networkCharge.dayRate' : 'networkCharge.nightRate') : String(b));
  const against = (v: number) => t(v < 99.5 ? 'networkCharge.less' : v > 100.5 ? 'networkCharge.more' : 'networkCharge.same', { v: num(Math.abs(v - 100)) });
  const point = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const [x, y] = [e.clientX - box.left - box.width / 2, e.clientY - box.top - box.height / 2];
    if (Math.hypot(x, y) > box.width * 0.06) setHour(Math.floor(((Math.atan2(y, x) / Math.PI + 0.5) * 12 + 24) % 24));
  };
  const [hx, hy] = at(206, hour + 0.5);
  return (
    <>
      <div className={css.picks}>
        <Pick label={t('networkCharge.season')} value={season} onPick={setSeason} options={[['summer', t('networkCharge.summer')], ['winter', t('networkCharge.winter')]]} />
        <Pick label={t('networkCharge.day')} value={free} onPick={setFree} options={[['work', t('networkCharge.work')], ['off', t('networkCharge.off')]]} />
        <Pick label={t('networkCharge.rules')} value={code} onPick={setCode} options={(['before', '2024', '2027'] as const).map((c) => [c, t(`networkCharge.rule.${c}`)] as const)} />
        <Pick label={t('networkCharge.measure')} value={measure} onPick={setMeasure} options={[['grid', t('networkCharge.grid')], ['use', t('networkCharge.use')]]} />
      </div>
      <p className={css.result} aria-live="polite">
        {t('networkCharge.noon', { day: t(`networkCharge.kind.${kind}`), year: year.year, noon: against(noon), evening: against(evening) })}{' '}
        {t('networkCharge.blocks', { noon: [...new Set(blocks.slice(10, 14).map(name))].join(', '), evening: [...new Set(blocks.slice(20, 22).map(name))].join(', ') })}
      </p>
      <svg viewBox="-14 -14 468 468" className={css.clock} role="img" aria-label={t('networkCharge.clockLabel')} onPointerMove={point} onPointerDown={point}>
        {runs(blocks).map(({ from, to, block }) => {
          const [x, y] = at(190, (from + to) / 2);
          return (
            <g key={from}>
              <path d={piece(177, 204, from, to)} className={css.block} data-block={code === 'before' ? block * 2 : block} />
              <text x={x} y={y} className={css.in} data-block={code === 'before' ? block * 2 : block}>{name(block)}</text>
            </g>
          );
        })}
        {HOURS.map((h) => (
          <g key={h}>
            <path d={piece(158, 173, h, h + 1)} className={css.price} data-step={stepOf(day.price[h]!, day.price)} />
            <path d={piece(HUB, reach(values[h]!), h, h + 1)} className={css.load} data-on={h === hour || undefined} data-under={(h >= 5 && (values[h] ?? 0) < night * 0.98) || undefined} />
          </g>
        ))}
        <circle cx={CENTRE} cy={CENTRE} r={reach(night)} className={css.night} />
        <path d={`M${at(HUB, hour + 0.5).join(' ')}L${hx} ${hy}`} className={css.hand} />
        {HOURS.filter((h) => h % 3 === 0).map((h) => {
          const [x, y] = at(216, h);
          return <text key={h} x={x} y={y} className={css.hour}>{h}</text>;
        })}
      </svg>
      <p className={css.read}>
        <strong>{clock(hour)}–{clock(hour + 1)}</strong>{' '}
        {t('networkCharge.read', { block: name(blocks[hour]!), grid: num(day.grid[hour] ?? 0), use: num(day.use[hour] ?? 0), price: num(day.price[hour] ?? 0) })}
      </p>
      <div className={css.sliders}>
        <label>
          {t('networkCharge.hour')} <b>{clock(hour)}</b>
          <input type="range" min={0} max={23} value={hour} aria-valuetext={clock(hour)} onChange={(e) => setHour(Number(e.target.value))} />
        </label>
        <label>
          {t('networkCharge.year')} <b>{year.year}</b>
          <input type="range" min={0} max={end} value={Math.round(player.time)} aria-valuetext={String(year.year)} onChange={(e) => player.choose(Number(e.target.value))} />
        </label>
        <button type="button" className={shared.play} onClick={player.toggle}>{t(player.playing ? 'lake.pause' : 'lake.play')}</button>
      </div>
      <ul className={css.key}>
        {(code === 'before' ? [2, 4] : [1, 2, 3, 4, 5]).map((b) => (
          <li key={b}><i className={css.block} data-block={b} />{code === 'before' ? t(b === 2 ? 'networkCharge.dayLong' : 'networkCharge.nightLong') : t('networkCharge.block', { b })}</li>
        ))}
        <li>{t('networkCharge.cheap')} {[0, 1, 2, 3, 4].map((s) => <i key={s} className={css.price} data-step={s} />)} {t('networkCharge.dear')}</li>
        <li><i className={css.load} />{t(`networkCharge.${measure}`)}</li>
        <li><i className={css.load} data-under="" />{t('networkCharge.under')}</li>
      </ul>
      {code !== 'before' && <p>{t('networkCharge.hits', { year: year.year, n: year.hits[measure][code], top: charge.top, rule: t(`networkCharge.rule.${code}`) })}</p>}
      {charge.left_out > 0 && <p className={css.note}>{t('networkCharge.leftOut', { count: charge.left_out })}</p>}
      <p className={css.note}>{t('networkCharge.why')}</p>
      <p className={css.note}>{t('networkCharge.sunNote')} {measure === 'use' && t('networkCharge.useNote')}</p>
      <Table
        head={[t('networkCharge.hour'), t('networkCharge.blockHead'), t('networkCharge.gridMw'), t('networkCharge.useMw'), t('networkCharge.priceEur')]}
        rows={HOURS.map((h) => [clock(h), name(blocks[h]!), num(day.grid[h] ?? 0), num(day.use[h] ?? 0), num(day.price[h] ?? 0)])}
      />
    </>
  ); // prettier-ignore
}
