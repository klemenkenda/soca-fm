// Rain: the reader says how high the level will go, then sees what was measured.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { Course, type Line } from './Course';
import { at, usePlayer, useRains, type RainCase } from './data';
import { WARNING } from './Gauge';
import { Known } from './Known';
import css from './radiation.module.css';
import { Stage } from './Stage';
import { hourMarks, useWords } from './words';

export function Rain() {
  const query = useRains();
  return <Known query={query} first>{(d) => (d.cases.length > 0 ? <Rains cases={d.cases} credits={d.attribution} /> : null)}</Known>;
}

function Rains({ cases, credits }: { cases: RainCase[]; credits: Parameters<typeof Attribution>[0]['credits'] }) {
  const { t, date } = useWords();
  const [chosen, choose] = useState(0);
  const c = cases[chosen]!;
  return (
    <>
      <p className={css.lead}>{t('radiation.rain.lead')}</p>
      <div className={css.chips} data-row="" role="group" aria-label={t('radiation.rain.which')}>
        {cases.map((k, i) => (
          <button key={k.name + k.start} type="button" aria-pressed={i === chosen} onClick={() => choose(i)}>
            {t('radiation.rain.case', { name: k.name, day: date(Date.parse(k.start)) })}
          </button>
        ))}
      </div>
      <Case key={c.name + c.start} c={c} />
      <div className={css.notes}>
        <p>
          <strong>{t('radiation.measured')}</strong> {t('radiation.rain.how')}
        </p>
        <details>
          <summary>{t('radiation.more')}</summary>
          <p>{t('radiation.rain.why')}</p>
          <p>{t('radiation.rain.warning', { v: WARNING })}</p>
          <p>{t('radiation.sceneNote')}</p>
        </details>
      </div>
      <Attribution credits={credits} />
    </>
  );
}

/** Hours a second. */
const RATE = 1.1;

function Case({ c }: { c: RainCase }) {
  const { t, num, clock, date } = useWords();
  const start = Date.parse(c.start);
  const end = (c.dose.length - 1) / 6;
  const rain = useMemo(() => {
    const first = c.rain.findIndex((v) => (v ?? 0) > 0);
    const last = c.rain.findLastIndex((v) => (v ?? 0) > 0);
    return { from: Math.max(0, first) / 2, to: (last + 1) / 2, sum: c.rain.reduce<number>((a, b) => a + (b ?? 0), 0) };
  }, [c]);
  const top = useMemo(() => c.dose.reduce((a, v, i) => ((v ?? 0) > a.v ? { v: v!, i } : a), { v: 0, i: 0 }), [c]);
  // the level just before the rain: what the rise is counted from
  const before = useMemo(() => {
    const some = c.dose.slice(0, Math.max(1, Math.round(rain.from * 6))).filter((v): v is number => v != null).sort((a, b) => a - b);
    return some[Math.floor(some.length / 2)] ?? c.usual.middle;
  }, [c, rain.from]);
  const player = usePlayer(end, RATE, rain.from);
  const [guess, setGuess] = useState(Math.round(before / 10) * 10 + 40);
  const [stage, setStage] = useState<'guess' | 'seen' | 'skipped'>('guess');
  const asking = stage === 'guess';
  const time = asking ? Math.min(player.time, rain.from) : player.time;
  const value = at(c.dose, time * 6);
  const falls = asking ? 0 : (c.rain[Math.min(c.rain.length - 1, Math.floor(time * 2))] ?? 0);
  const lines = useMemo((): Line[] => [{ id: 'dose', kind: 'level', points: c.dose.map((v, i) => [i / 6, v ?? null] as const).filter((p) => p[1] !== null) }], [c]);
  const bars = useMemo(() => ({ data: c.rain.map((v, i) => ({ from: i / 2, to: (i + 1) / 2, v: v ?? 0 })), most: Math.max(6, ...c.rain.map((v) => v ?? 0)), kind: 'rain' as const, title: t('radiation.rain.bars') }), [c, t]);
  const marks = useMemo(() => hourMarks(start, end, 3, clock), [start, end, clock]);
  const now = start + time * 3_600_000;
  const fell = c.rain.reduce<number>((a, v, i) => a + (v ?? 0) * Math.min(1, Math.max(0, time * 2 - i)), 0);
  const over = time > (top.i / 6) - 0.05;
  const reveal = (how: 'seen' | 'skipped') => {
    setStage(how);
    if (how === 'seen') player.start(rain.from);
    else player.choose(top.i / 6);
  };
  const off = guess - top.v;
  return (
    <>
      <Stage
        air={{ rain: falls, snow: 0, time: now, clear: falls > 0 ? 0 : asking ? 0.35 : time < rain.from ? 0.75 : 0.45, gather: 0, lying: Math.max(0, (value ?? before) - before), ground: 1 }}
        value={value}
        usual={c.usual}
        guess={asking || stage === 'seen' ? guess : null}
        playing={player.playing}
      >
        <p className={css.tag}>{t('radiation.at', { name: c.name, day: date(now) })}</p>
        <h3>{clock(now)}</h3>
        <p>{asking ? t('radiation.rain.soon', { mm: num(rain.sum), h: num(rain.to - rain.from, 1) }) : falls > 0 ? t('radiation.rain.falls', { mm: num(falls, 1) }) : time < rain.from ? t('radiation.rain.none') : t('radiation.rain.fell', { mm: num(fell) })}</p>
        {!asking && time > rain.from && value !== null && value - before >= 3 && <p>{t('radiation.above', { v: num(value - before) })}</p>}
      </Stage>
      {asking ? (
        <div className={css.ask}>
          <h4 id="radiation-ask">{t('radiation.rain.ask')}</h4>
          <label className={css.slider}>
            <span>{t('radiation.rain.guess')}</span>
            <output>{t('radiation.nsv', { v: num(guess) })}</output>
            <input type="range" aria-label={t('radiation.rain.guess')} min={50} max={300} step={5} value={guess} onChange={(e) => setGuess(Number(e.target.value))} aria-valuetext={t('radiation.nsv', { v: num(guess) })} />
          </label>
          <div className={css.chips}>
            <button type="button" className={css.play} onClick={() => reveal('seen')}>
              {t('radiation.rain.show')}
            </button>
            <button type="button" onClick={() => reveal('skipped')}>
              {t('radiation.rain.skip')}
            </button>
          </div>
        </div>
      ) : (
        <div className={css.controls}>
          <button type="button" className={css.play} onClick={player.toggle}>
            {t(player.playing ? 'lake.pause' : 'lake.play')}
          </button>
          <button type="button" className={css.second} onClick={() => player.choose(top.i / 6)}>
            {t('radiation.rain.toTop')}
          </button>
        </div>
      )}
      <Course
        end={end}
        time={time}
        onTime={(v) => player.choose(asking ? Math.min(v, rain.from) : v)}
        step={1 / 6}
        label={t('radiation.rain.slider')}
        say={value === null ? clock(now) : t('radiation.say', { time: clock(now), v: num(value) })}
        marks={marks}
        usual={c.usual}
        usualText={t('radiation.usualBand')}
        lines={lines}
        until={asking ? rain.from : stage === 'seen' && player.playing ? time : undefined}
        guess={asking || stage === 'seen' ? { y: guess, text: t('radiation.rain.yours', { v: num(guess) }) } : null}
        top={300}
        bars={bars}
        title={t('radiation.level')}
      />
      {!asking && over && !player.playing && (
        <p className={css.result} role="status">
          {t('radiation.rain.top', { v: num(top.v), rise: num(top.v - before), mm: num(rain.sum) })}{' '}
          {stage === 'seen' && t(Math.abs(off) <= 12 ? 'radiation.rain.right' : off > 0 ? 'radiation.rain.tooHigh' : 'radiation.rain.tooLow', { v: num(guess) })}
        </p>
      )}
    </>
  );
}
