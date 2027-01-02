// Four dry, still days: without wind the level rises through the night and falls after sunrise.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { formatShown } from '../../format';
import { sunAt } from './air';
import { Course, type Line } from './Course';
import { at, levelOf, useNights, usePlayer, type NightPlace } from './data';
import { Known } from './Known';
import css from './radiation.module.css';
import { Stage } from './Stage';
import { hourMarks, hourOf, useWords } from './words';

export function Night() {
  return <Known query={useNights()}>{(d) => (d.places.length > 0 ? <Nights places={d.places} credits={d.attribution} /> : null)}</Known>;
}

const HALF = 1_800_000;
/** m/s, below which the air hardly mixes. */
const CALM = 1.5;

function Nights({ places, credits }: { places: NightPlace[]; credits: Parameters<typeof Attribution>[0]['credits'] }) {
  const { t, lang, num, clock, date, short } = useWords();
  const [chosen, choose] = useState(0);
  const p = places[chosen]!;
  const start = Date.parse(p.start);
  const end = (p.dose.length - 1) / 2;
  // every place goes on from the same time, so that they can be compared
  const player = usePlayer(end, 5, 19);
  const afternoon = useMemo(() => levelOf(p.dose.filter((_, i) => { const h = hourOf(start + i * HALF); return h >= 13 && h < 18; })), [p, start]);
  const top = useMemo(() => Math.max(...p.dose.map((v) => v ?? 0)), [p]);
  const lines = useMemo((): Line[] => [{ id: 'dose', kind: 'level', points: p.dose.map((v, i) => [i / 2, v ?? null] as const) }], [p]);
  const bars = useMemo(() => ({ data: p.wind.map((v, i) => ({ from: i / 2, to: (i + 1) / 2, v: v ?? 0 })), most: 8, kind: 'wind' as const, title: t('radiation.night.bars') }), [p, t]);
  // the days, each at its midnight
  const marks = useMemo(() => hourMarks(start, end, 24, short), [start, end, short]);
  const dark = useMemo(() => {
    const out: [number, number][] = [];
    for (let h = 0; h <= end; h += 0.5) {
      if (sunAt(start + h * 3_600_000).height > 0) continue;
      const last = out.at(-1);
      if (last && last[1] === h) last[1] = h + 0.5;
      else out.push([h, h + 0.5]);
    }
    return out;
  }, [start, end]);
  const behind = useMemo(() => (x: (v: number) => number, height: number) => dark.map(([a, b]) => <rect key={a} x={x(a)} width={x(Math.min(end, b)) - x(a)} y={24} height={height - 24} className={css.dark} />), [dark, end]);
  const now = start + player.time * 3_600_000;
  const [value, wind] = [at(p.dose, player.time * 2), at(p.wind, player.time * 2)];
  const above = value === null ? 0 : value - afternoon.middle;
  const share = Math.max(0, above) / Math.max(1, afternoon.middle);
  return (
    <>
      <p className={css.lead}>{t('radiation.night.lead')}</p>
      <div className={css.chips} role="group" aria-label={t('radiation.whatif.place')}>
        {places.map((k, i) => (
          <button key={k.entity_id} type="button" aria-pressed={i === chosen} onClick={() => choose(i)}>
            {k.name}
          </button>
        ))}
      </div>
      <Stage
        air={{ rain: 0, snow: 0, time: now, clear: 0.95, gather: (wind ?? 0) > 2 * CALM ? 0 : Math.min(1, share / 0.25), lying: 0, ground: 1 }}
        value={value}
        usual={afternoon}
        sub={t('radiation.night.usual', { v: num(afternoon.middle) })}
        playing={player.playing}
      >
        <p className={css.tag}>{t('radiation.at', { name: p.name, day: date(now) })}</p>
        <h3>{clock(now)}</h3>
        {wind !== null && <p>{t(wind < CALM ? 'radiation.night.calm' : 'radiation.night.wind', { v: formatShown(wind, 'm/s', lang) })}</p>}
        {share >= 0.05 && <p>{t('radiation.night.above', { v: num(share * 100) })}</p>}
      </Stage>
      <div className={css.controls}>
        <button type="button" className={css.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
      </div>
      <Course
        end={end}
        time={player.time}
        onTime={player.choose}
        step={0.5}
        label={t('radiation.night.slider')}
        say={value === null ? clock(now) : t('radiation.say', { time: `${date(now)}, ${clock(now)}`, v: num(value) })}
        marks={marks}
        usual={afternoon}
        usualText={t('radiation.night.band')}
        lines={lines}
        top={Math.max(200, top)}
        bars={bars}
        title={t('radiation.level')}
        behind={behind}
      />
      <div className={css.notes}>
        <p>
          <strong>{t('radiation.measured')}</strong> {t('radiation.night.how')}
        </p>
        <details>
          <summary>{t('radiation.more')}</summary>
          <p>{t('radiation.night.why')}</p>
          <p>{t('radiation.sceneNote')}</p>
        </details>
      </div>
      <Attribution credits={credits} />
    </>
  );
}
