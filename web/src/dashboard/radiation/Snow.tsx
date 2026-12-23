// A winter day by day: the deeper the snow, the less comes through from the ground. Under it the depth itself.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { Course, type Line } from './Course';
import { at, levelOf, usePlayer, useWinters, type SnowSeason } from './data';
import { Known } from './Known';
import css from './radiation.module.css';
import { leftUnder } from './rules';
import { Stage } from './Stage';
import { useWords } from './words';

const DAY = 86_400_000;

export function Snow() {
  return <Known query={useWinters()}>{(d) => (d.winters.length > 0 ? <Winters winters={d.winters} credits={d.attribution} /> : null)}</Known>;
}

function Winters({ winters, credits }: { winters: SnowSeason[]; credits: Parameters<typeof Attribution>[0]['credits'] }) {
  const { t } = useWords();
  const [chosen, choose] = useState(0);
  const w = winters[chosen]!;
  return (
    <>
      <p className={css.lead}>{t('radiation.snow.lead')}</p>
      <div className={css.chips} data-row="" role="group" aria-label={t('radiation.snow.which')}>
        {winters.map((k, i) => (
          <button key={`${k.entity_id} ${k.year}`} type="button" aria-pressed={i === chosen} onClick={() => choose(i)}>
            {t('radiation.snow.case', { name: k.name, winter: `${k.year}/${(k.year + 1) % 100}` })}
          </button>
        ))}
      </div>
      <Winter key={`${w.entity_id} ${w.year}`} w={w} />
      <div className={css.notes}>
        <p>
          <strong>{t('radiation.measured')}</strong> {t('radiation.snow.how')}
        </p>
        <details>
          <summary>{t('radiation.more')}</summary>
          <p>{t('radiation.snow.rule')}</p>
          <p>{t('radiation.snow.others')}</p>
          <p>{t('radiation.sceneNote')}</p>
        </details>
      </div>
      <Attribution credits={credits} />
    </>
  );
}

function Winter({ w }: { w: SnowSeason }) {
  const { t, num, date, month } = useWords();
  const start = Date.parse(w.first);
  const end = w.dose.length - 1;
  // the usual level of this winter: its own days without snow
  const usual = useMemo(() => levelOf(w.dose.filter((_, i) => w.depth[i] === 0)), [w]);
  const deepest = useMemo(() => w.depth.reduce((a, v, i) => ((v ?? 0) > a.v ? { v: v!, i } : a), { v: 0, i: 0 }), [w]);
  const player = usePlayer(end, 12, deepest.i);
  const i = Math.round(player.time);
  const [value, cm] = [at(w.dose, player.time), at(w.depth, player.time) ?? 0];
  const fresh = Math.max(0, (w.depth[i] ?? 0) - (w.depth[Math.max(0, i - 1)] ?? 0));
  const lines = useMemo((): Line[] => {
    const level: Line = { id: 'dose', kind: 'level', points: w.dose.map((v, k) => [k, v ?? null] as const) };
    return w.shows ? [{ id: 'rule', kind: 'faint', points: w.depth.map((v, k) => [k, v == null ? null : usual.middle * leftUnder(v)] as const) }, level] : [level];
  }, [w, usual]);
  const bars = useMemo(() => ({ data: w.depth.map((v, k) => ({ from: k, to: k + 1, v: v ?? 0 })), most: Math.max(60, deepest.v), kind: 'snow' as const, title: t('radiation.snow.bars') }), [w, deepest, t]);
  const marks = useMemo(
    () => w.dose.flatMap((_, k) => (new Date(start + k * DAY).getUTCDate() === 1 ? [{ at: k, text: month(start + k * DAY + DAY / 2) }] : [])),
    [w, start, month],
  );
  const now = start + i * DAY + DAY / 2;
  const share = value === null ? 1 : Math.min(1, value / usual.middle);
  return (
    <>
      <Stage
        air={{ rain: Math.min(14, fresh), snow: cm, time: now, clear: fresh > 0 ? 0.1 : 0.85, gather: 0, lying: 0, ground: w.shows ? share : 1 }}
        value={value}
        usual={usual}
        sub={t('radiation.snow.usual', { v: num(usual.middle) })}
        playing={player.playing}
        falling="snow"
      >
        <p className={css.tag}>{w.name}</p>
        <h3>{date(now)}</h3>
        <p>{cm >= 0.5 ? t('radiation.snow.depth', { v: num(cm) }) : t('radiation.snow.bare')}</p>
        {w.shows ? cm >= 5 && value !== null && value < usual.middle && <p>{t('radiation.snow.less', { v: num((1 - share) * 100) })}</p> : <p>{t('radiation.snow.not', { name: w.name })}</p>}
      </Stage>
      <div className={css.controls}>
        <button type="button" className={css.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
        <button type="button" className={css.second} onClick={() => player.choose(deepest.i)}>
          {t('radiation.snow.toDeepest')}
        </button>
      </div>
      <Course
        end={end}
        time={player.time}
        onTime={(v) => player.choose(Math.round(v))}
        step={1}
        label={t('radiation.snow.slider')}
        say={t('radiation.snow.say', { day: date(now), v: value === null ? '–' : num(value), cm: num(cm) })}
        marks={marks}
        usual={usual}
        usualText={t('radiation.snow.band')}
        lines={lines}
        top={150}
        bars={bars}
        title={t(w.shows ? 'radiation.snow.level' : 'radiation.level')}
      />
    </>
  );
}
