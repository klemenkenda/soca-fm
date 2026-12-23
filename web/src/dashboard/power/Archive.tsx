// What ELES measured on its lines in 2015 and 2016. The year stands beside the picture all the time: it is long ago.
import { useMemo, useState } from 'react';

import { Attribution } from '../../components/Attribution';
import { Answer } from '../../components/states';
import { usePlayer } from '../radiation/data';
import shared from '../radiation/radiation.module.css';
import { useWords } from '../radiation/words';
import { at, useLines, type Country, type Lines } from './data';
import { PowerMap } from './PowerMap';
import css from './power.module.css';
import { Closed, Legend, Picker } from './Today';

export function Archive() {
  const [date, choose] = useState('2016-01-20');
  const query = useLines(date);
  return (
    <Answer query={query}>
      {(d) =>
        d.allowed && d.first ? (
          <Hours d={d} date={date} onDate={choose} />
        ) : (
          <Closed />
        )
      }
    </Answer>
  );
}

function Hours({ d, date, onDate }: { d: Lines; date: string; onDate: (v: string) => void }) {
  const { t, num, clock, date: long } = useWords();
  const start = Date.parse(d.first!);
  const steps = Math.max(1, ...d.lines.map((l) => l.mw.length));
  const player = usePlayer(steps - 1, 1.2, 12);
  const i = Math.min(steps - 1, Math.round(player.time));
  const now = start + i * 3_600_000;
  const lines = useMemo(() => d.lines.map((l) => ({ entity: l.entity_id, out: l.out ?? null, mw: at(l.mw, i) })), [d, i]);
  const borders = useMemo(() => Object.fromEntries(Object.entries(d.borders).map(([c, v]) => [c, at(v, i)])) as Partial<Record<Country, number | null>>, [d, i]);
  return (
    <>
      <p className={shared.lead}>{t('power.archive.lead')}</p>
      <Picker date={date} first={d.first_day} last={d.last_day} onDate={onDate} />
      <div className={css.scene}>
        <PowerMap borders={borders} lines={lines} label={t('power.archive.map', { time: clock(now), day: long(now) })} />
        <section className={css.card} aria-live={player.playing ? 'off' : 'polite'}>
          <p className={css.when}>{long(now)}</p>
          <h3>{clock(now)}</h3>
          <p>{t('power.archive.old')}</p>
        </section>
      </div>
      <Legend />
      <div className={shared.controls}>
        <button type="button" className={shared.play} onClick={player.toggle}>
          {t(player.playing ? 'lake.pause' : 'lake.play')}
        </button>
        <label className={`${shared.slider} ${css.hours}`}>
          <span>{t('power.time')}</span>
          <output>{clock(now)}</output>
          <input type="range" min={0} max={steps - 1} step={1} value={i} onChange={(e) => player.choose(Number(e.target.value))} aria-label={t('power.time')} aria-valuetext={clock(now)} />
        </label>
      </div>
      <div className={shared.notes}>
        <p>
          <strong>{t('power.archive.proof')}</strong> {t('power.archive.how', { n: num(0.95 * 100), m: num(1.04 * 100) })}
        </p>
        <details>
          <summary>{t('power.more')}</summary>
          <p>{t('power.archive.rest')}</p>
          <p>{t('power.grid')}</p>
        </details>
      </div>
      <Attribution credits={d.attribution} />
    </>
  );
}
