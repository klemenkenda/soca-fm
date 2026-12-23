// One storm in the valley under Nanos: its course moves the picture and the gauge, and it stands among all the others.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { useWidth } from '../buoy/parts';
import { Course, type Line } from '../radiation/Course';
import { at, usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { hourMarks, useWords } from '../radiation/words';
import { useStill } from '../through/still';
import { All } from './All';
import css from './burja.module.css';
import { chosenOf, useCourse, useStorms, type StormCourse, type Storms } from './data';
import { Gauge } from './Gauge';
import { Place } from './Place';
import { kmh } from './wind';

export function Scene() {
  const { t } = useWords();
  return <Answer query={useStorms()}>{(d) => (d.storms.length > 0 && d.usual ? <Among all={d} usual={d.usual} /> : <p>{t('burja.none')}</p>)}</Answer>;
}

type Usual = NonNullable<Storms['usual']>;

function Among({ all, usual }: { all: Storms; usual: Usual }) {
  const { t, num, date } = useWords();
  const some = useMemo(() => chosenOf(all.storms), [all]);
  const [start, choose] = useState(some[0]!.storm.start);
  const course = useCourse(start);
  const rule = all.rule;
  return (
    <>
      <p className={shared.lead}>{t('burja.lead')}</p>
      <div className={shared.chips} data-row="" role="group" aria-label={t('burja.which')}>
        {some.map(({ kind, storm }) => (
          <button key={kind} type="button" aria-pressed={storm.start === start} onClick={() => choose(storm.start)}>
            {t(`burja.kind.${kind}`, { day: date(Date.parse(storm.start)) })}
          </button>
        ))}
      </div>
      <Answer query={course}>{(c) => <Storm key={c.storm.start} c={c} usual={usual} />}</Answer>
      <All storms={all.storms} start={start} onChoose={choose} />
      <div className={shared.notes}>
        <p>
          <strong>{t('burja.measured')}</strong> {t('burja.how')}
        </p>
        <details>
          <summary>{t('burja.more')}</summary>
          <p>{t('burja.rule', { gust: num(kmh(rule.gust)), from: num(rule.from_deg), to: num(rule.to_deg), least: num(rule.readings), pause: num(rule.pause_h) })}</p>
          <p>{all.first && all.last && t('burja.since', { first: date(Date.parse(all.first)), last: date(Date.parse(all.last)) })}</p>
          <p>{t('burja.drawn')}</p>
          <p>{t('burja.terrainNotice')}</p>
        </details>
      </div>
      <Attribution credits={all.attribution} />
    </>
  );
}

function Storm({ c, usual }: { c: StormCourse; usual: Usual }) {
  const { t, num, clock, date, short } = useWords();
  const { ref, width } = useWidth();
  const still = useStill();
  const narrow = width > 0 && width < 760;
  const height = narrow ? Math.round(width * 0.8) : Math.min(540, Math.round(width * 0.45));
  const start = Date.parse(c.first);
  const perHour = 3600 / c.step_s;
  const end = (c.gust.length - 1) / perHour;
  const top = (Date.parse(c.storm.gust_at) - start) / 3_600_000;
  // a storm of any length plays in 20 to 40 seconds; it opens at its strongest gust
  const player = usePlayer(end, Math.min(2, Math.max(0.8, end / 30)), top);
  const i = player.time * perHour;
  // where there is no reading, no number is said; the picture goes on from the last one
  const known = c.gust[Math.round(i)] != null;
  const gust = at(c.gust, i) ?? 0;
  const mean = Math.min(gust, at(c.mean, i) ?? 0);
  const from = c.direction[Math.round(i)] ?? 65;
  const warm = c.temperature[Math.round(i)];
  const now = start + player.time * 3_600_000;
  // what the picture shows changes with these alone, not with every frame
  const weather = useMemo(() => ({ mean, gust, from, time: now }), [mean, gust, from, now]);
  const lines = useMemo(
    (): Line[] => [
      { id: 'mean', kind: 'faint', points: c.mean.map((v, k) => [k / perHour, v == null ? null : kmh(v)] as const) },
      { id: 'gust', kind: 'level', points: c.gust.map((v, k) => [k / perHour, v == null ? null : kmh(v)] as const) },
    ],
    [c, perHour],
  );
  const marks = useMemo(() => {
    const every = end > 40 ? 12 : end > 20 ? 6 : 3;
    return hourMarks(start, end, every, (ms) => (clock(ms) === '00:00' ? short(ms) : clock(ms)));
  }, [start, end, clock, short]);
  const band = useMemo(() => ({ low: kmh(usual.low), middle: kmh(usual.middle), high: kmh(usual.high) }), [usual]);
  return (
    <div ref={ref}>
      {width > 0 && (
        <>
          <div className={css.stage} data-narrow={narrow || undefined}>
            <div className={css.picture} style={{ height }}>
              <Place weather={weather} still={still} width={width} height={height} />
            </div>
            <div className={css.over}>
              <section className={css.card} aria-live={player.playing ? 'off' : 'polite'}>
                <p className={css.tag}>{t('burja.at', { day: date(now) })}</p>
                <h3>{clock(now)}</h3>
                <p>{known ? t('burja.wind', { mean: num(kmh(mean)), side: t(`burja.side.${Math.round(from / 45) % 8}`) }) : t('burja.gap')}</p>
                {warm != null && <p>{t('burja.warm', { v: num(warm, 1) })}</p>}
              </section>
              <section className={css.card}>
                <Gauge gust={known ? gust : null} usual={usual} top={c.storm.gust} />
              </section>
            </div>
          </div>
          <p className={css.note}>
            {t('burja.legend')} <a href="https://doi.org/10.5270/ESA-c5d3d65">{t('burja.terrain')}</a>
          </p>
        </>
      )}
      <div className={shared.controls}>
        <button type="button" className={shared.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
        <button type="button" className={shared.second} onClick={() => player.start(0)}>
          {t('burja.fromStart')}
        </button>
        <button type="button" className={shared.second} onClick={() => player.choose(top)}>
          {t('burja.toTop')}
        </button>
      </div>
      <div className={css.course}>
        <Course
          end={end}
          time={player.time}
          onTime={player.choose}
          step={1 / perHour}
          label={t('burja.slider')}
          say={known ? t('burja.say', { time: clock(now), v: num(kmh(gust)) }) : clock(now)}
          marks={marks}
          usual={band}
          lines={lines}
          top={150}
          title={t('burja.courseTitle')}
        />
      </div>
    </div>
  );
}
