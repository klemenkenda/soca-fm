// The what-if: rain, snow and a still or windy night are set by hand, and our own rules say what the level would do.
// All of it is calculated, and says so.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { Course, type Line } from './Course';
import { usePlayer, useRains, useRules } from './data';
import { Known } from './Known';
import css from './radiation.module.css';
import { HOURS, PER_HOUR, RAIN_AT, stillCounts, typicalRise, whatIf, type Choice, type Rules } from './rules';
import { Stage } from './Stage';
import { useWords } from './words';

export function WhatIf() {
  return <Known query={useRules()}>{(d) => (d.places.length > 0 ? <Play rules={d} /> : null)}</Known>;
}

const PRESETS: { id: string; choice: Choice }[] = [
  { id: 'ordinary', choice: { mm: 0, hours: 2, snow: 0, still: false } },
  { id: 'rainy', choice: { mm: 15, hours: 3, snow: 0, still: false } },
  { id: 'snowy', choice: { mm: 0, hours: 2, snow: 100, still: false } },
  { id: 'still', choice: { mm: 0, hours: 2, snow: 0, still: true } },
];
/** The clock at the start of the day that is shown: 12 UTC is two in the afternoon in summer. */
const FROM = 14;
/** The only place whose own winters gave the rule for snow. */
const SNOW_RULE_FROM = 'Rateče';
const same = (a: Choice, b: Choice) => a.mm === b.mm && (a.mm === 0 || a.hours === b.hours) && a.snow === b.snow && a.still === b.still;

function Play({ rules }: { rules: Rules }) {
  const { t, num } = useWords();
  const [where, setWhere] = useState(rules.places[0]!.entity_id);
  const place = rules.places.find((p) => p.entity_id === where) ?? rules.places[0]!;
  const [c, setC] = useState<Choice>(PRESETS[1]!.choice);
  const out = useMemo(() => whatIf(rules, place, c), [rules, place, c]);
  const player = usePlayer(HOURS, 2.2, RAIN_AT + 1.5);
  const now = out.points[Math.min(out.points.length - 1, Math.round(player.time * PER_HOUR))]!;
  const night = stillCounts(c, place);
  const raining = c.mm > 0 && player.time >= RAIN_AT && player.time < RAIN_AT + c.hours;
  const lines = useMemo((): Line[] => [{ id: 'rule', kind: 'rule', points: out.points.map((p) => [p.h, p.value] as const) }], [out]);
  const band = useMemo(() => out.points.map((p) => ({ x: p.h, low: p.low, high: p.high })), [out]);
  const bars = useMemo(() => {
    if (c.mm === 0) return undefined;
    const each = c.mm / (c.hours * 2);
    return { data: Array.from({ length: c.hours * 2 }, (_, i) => ({ from: RAIN_AT + i / 2, to: RAIN_AT + (i + 1) / 2, v: each })), most: Math.max(10, each), kind: 'rain' as const, title: t('radiation.rain.bars') };
  }, [c.mm, c.hours, t]);
  const marks = useMemo(() => [0, 4, 8, 12, 16, 20, 24].map((h) => ({ at: h, text: `${(FROM + h) % 24}:00` })), []);
  const set = (part: Partial<Choice>) => setC((v) => ({ ...v, ...part }));
  const pick = (choice: Choice) => {
    setC(choice);
    const shown = whatIf(rules, place, choice);
    player.choose(shown.top.h);
  };
  const usual = place.usual.middle;
  const [rise, less] = [out.top.value - out.base, usual - out.base];
  const text = [
    c.snow > 0 && t(place.name === SNOW_RULE_FROM ? 'radiation.whatif.less' : 'radiation.whatif.lessAs', { v: num(less) }),
    c.mm > 0 && t('radiation.whatif.rise', { v: num(rise), h: num(Math.max(1, out.backAfter ?? 0)) }),
    night && t('radiation.whatif.night', { v: num(rise) }),
  ].filter(Boolean);
  const time = `${Math.floor(FROM + player.time) % 24}:${String(Math.round((player.time % 1) * 6) % 6)}0`;
  const slider = (id: 'mm' | 'hours' | 'snow', min: number, max: number, step: number, unit: string, disabled = false) => (
    <label className={css.slider}>
      <span>{t(`radiation.whatif.${id}`)}</span>
      <output>{t(`radiation.whatif.${unit}`, { v: num(c[id], 1) })}</output>
      <input type="range" aria-label={t(`radiation.whatif.${id}`)} min={min} max={max} step={step} value={c[id]} disabled={disabled} onChange={(e) => set({ [id]: Number(e.target.value) })} aria-valuetext={t(`radiation.whatif.${unit}`, { v: num(c[id], 1) })} />
    </label>
  );
  return (
    <>
      <p className={css.lead}>{t('radiation.whatif.lead')}</p>
      <div className={css.chips} role="group" aria-label={t('radiation.whatif.presets')}>
        {PRESETS.map((p) => (
          <button key={p.id} type="button" aria-pressed={same(p.choice, c)} onClick={() => pick(p.choice)} disabled={p.choice.still && !place.still}>
            {t(`radiation.whatif.preset.${p.id}`)}
          </button>
        ))}
      </div>
      <Stage
        air={{
          rain: raining ? c.mm / (c.hours * 2) : 0,
          snow: c.snow,
          time: (c.snow > 0 ? Date.UTC(2026, 1, 1, FROM - 1) : Date.UTC(2026, 6, 1, FROM - 2)) + player.time * 3_600_000,
          clear: raining ? 0 : c.mm > 0 ? 0.4 : 0.9,
          gather: night ? Math.max(0, now.value - out.base) / Math.max(1, out.top.value - out.base) : c.still ? 0.3 : 0,
          lying: c.mm > 0 ? now.value - out.base : 0,
          ground: out.base / usual,
        }}
        value={now.value}
        usual={place.usual}
        sub={t('radiation.whatif.band', { low: num(now.low), high: num(now.high) })}
        playing={player.playing}
      >
        <p className={css.tag}>{t('radiation.whatif.calculated')}</p>
        <h3>{t('radiation.whatif.moment', { name: place.name, time })}</h3>
        {text.length > 0 ? text.map((s) => <p key={String(s)}>{s}</p>) : <p>{t('radiation.whatif.nothing')}</p>}
      </Stage>
      <div className={css.controls}>
        <button type="button" className={css.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
        <div className={css.chips} style={{ margin: 0 }} role="group" aria-label={t('radiation.whatif.place')}>
          {rules.places.map((p) => (
            <button key={p.entity_id} type="button" aria-pressed={p === place} onClick={() => setWhere(p.entity_id)}>
              {p.name}
            </button>
          ))}
        </div>
      </div>
      <div className={css.sliders}>
        {slider('mm', 0, 50, 1, 'mmV')}
        {slider('hours', 0.5, 10, 0.5, 'hoursV', c.mm === 0)}
        {slider('snow', 0, 130, 5, 'cmV')}
        <div className={css.slider} role="group" aria-label={t('radiation.whatif.wind')}>
          <span>{t('radiation.whatif.wind')}</span>
          <div className={css.chips} style={{ gridColumn: '1 / -1', margin: 0 }}>
            {[false, true].map((v) => (
              <button key={String(v)} type="button" aria-pressed={c.still === v} onClick={() => set({ still: v })}>
                {t(v ? 'radiation.whatif.still' : 'radiation.whatif.windy')}
              </button>
            ))}
          </div>
          {c.still && !night && <small>{t(place.still ? 'radiation.whatif.notTogether' : 'radiation.whatif.noNights', { name: place.name })}</small>}
        </div>
      </div>
      <Course
        end={HOURS}
        time={player.time}
        onTime={player.choose}
        step={0.5}
        label={t('radiation.whatif.slider')}
        say={t('radiation.say', { time, v: num(now.value) })}
        marks={marks}
        usual={place.usual}
        usualText={t('radiation.usualBand')}
        lines={lines}
        band={band}
        top={200}
        bars={bars}
        title={t('radiation.whatif.level')}
      />
      <div className={css.notes}>
        <p>
          <strong>{t('radiation.whatif.calculated')}</strong> {t('radiation.whatif.how')} {t('radiation.whatif.sun')}
        </p>
        <Twice rules={rules} />
        <details>
          <summary>{t('radiation.more')}</summary>
          <p>{t('radiation.whatif.rain')}</p>
          <p>{t('radiation.whatif.snowNote')}</p>
          <p>{t('radiation.whatif.nightNote')}</p>
          <p>{t('radiation.sceneNote')}</p>
        </details>
      </div>
      <Attribution credits={rules.attribution} />
    </>
  );
}

/** The example of a rain at one of these places that went farthest above the rule, beside what the rule says of it. */
function Twice({ rules }: { rules: Rules }) {
  const { t, num, date } = useWords();
  const { data } = useRains();
  const most = useMemo(
    () =>
      (data?.cases ?? [])
        .filter((c) => rules.places.some((p) => p.entity_id === c.entity_id))
        .map((c) => {
          const first = c.rain.findIndex((v) => (v ?? 0) > 0);
          const dry = c.dose.slice(0, Math.max(1, first * 3)).filter((v): v is number => v != null).sort((a, b) => a - b);
          const mm = c.rain.reduce<number>((a, v) => a + (v ?? 0), 0);
          return { c, mm, rise: Math.max(...c.dose.map((v) => v ?? 0)) - (dry[Math.floor(dry.length / 2)] ?? c.usual.middle), rule: typicalRise(c.factor, mm) };
        })
        .sort((a, b) => b.rise / b.rule - a.rise / a.rule)[0],
    [data, rules],
  );
  if (!most || most.rise < 1.5 * most.rule) return null;
  return <p>{t('radiation.whatif.twice', { name: most.c.name, day: date(Date.parse(most.c.start)), mm: num(most.mm), rise: num(most.rise), rule: num(most.rule) })}</p>;
}
