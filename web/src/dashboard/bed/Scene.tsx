// The river cut open at Petanjci: the same flow, year by year, and the water ever lower beside a person.
import { useEffect, useRef, useState } from 'react';

import { Link } from '../../components/Link';
import { Attribution } from '../../components/Attribution';
import { useWidth } from '../buoy/parts';
import board from '../dashboard.module.css';
import css from '../lake/lake.module.css';
import { useStill } from '../through/still';
import { Bank } from './Bank';
import own from './bed.module.css';
import { choose, FLOWS, GAUGES, RARE, SOURCES, useChosen, type AtFlow, type Mura } from './data';
import { useWords } from './words';

/** How long a year stands in Play. */
const YEAR_MS = 330;

export function Scene({ mura }: { mura: Mura }) {
  const { t, num, span, against } = useWords();
  const { ref, width } = useWidth();
  const still = useStill();
  const { flow, time } = useChosen();
  const [playing, setPlaying] = useState(false);
  const river = mura.petanjci;
  const [first, last] = [river.firstYear, river.lastYear];
  const then = river.inPeriod(flow, 'then');
  const at: AtFlow | null = typeof time === 'number' ? river.atFlow(flow, time) : river.inPeriod(flow, time);
  // a year without a number of its own keeps the water where the year before had it, and the card says so
  let held = at;
  if (typeof time === 'number') for (let y = time - 1; !held && y >= first; y--) held = river.atFlow(flow, y);
  held ??= then;

  // the next page begins with today again
  useEffect(() => () => choose(null), []);
  const now = useRef(time);
  useEffect(() => {
    now.current = time;
  }, [time]);
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      const next = typeof now.current === 'number' ? now.current + 1 : first;
      choose({ time: Math.min(last, next) });
      if (next >= last) setPlaying(false);
    }, YEAR_MS);
    return () => window.clearInterval(timer);
  }, [playing, first, last]);
  const go = (what: Parameters<typeof choose>[0]) => {
    setPlaying(false);
    choose(what);
  };

  const narrow = width > 0 && width < 760;
  const height = narrow ? Math.round(width * 0.95) : Math.min(620, Math.round(width / 2));
  const name = typeof time === 'number' ? String(time) : span(time);
  const lower = at && then ? Math.round(then.level) - Math.round(at.level) : null;
  return (
    <div ref={ref}>
      <div className={own.flows}>
        <span id="bed-flow">{t('bed.flow')}</span>
        <div className={board.segment} role="group" aria-labelledby="bed-flow">
          {FLOWS.map((f) => (
            <button key={f} type="button" aria-pressed={flow === f} onClick={() => go({ flow: f })}>
              {t(narrow ? 'bed.flowShort' : `bed.flows.${f}`, { flow: f })}
            </button>
          ))}
        </div>
      </div>
      {width > 0 && !(then && held) && <p>{t('bed.none')}</p>}
      {width > 0 && then && held && (
        <>
          <div className={css.scene} data-narrow={narrow || undefined}>
            <div className={css.picture} style={{ height }}>
              <Bank
                then={then.level}
                level={held.level}
                still={still}
                width={width}
                height={height}
                narrow={narrow}
                words={{
                  then: t('bed.at', { when: span('then'), v: num(then.level) }),
                  now: time === 'then' ? null : at ? t('bed.at', { when: name, v: num(at.level) }) : t('bed.unknownShort', { when: name }),
                  change: at && `${num(Math.round(at.level) - Math.round(then.level))} cm`,
                  drawn: t('bed.drawn'),
                  person: t('bed.person'),
                  label: `${t('bed.sceneLabel', { flow })} ${at ? t('bed.at', { when: name, v: num(at.level) }) : t('bed.unknown', { when: name })}`,
                }}
              />
            </div>
            <div className={css.cards} aria-live={playing ? 'off' : 'polite'}>
              <section className={css.card}>
                <p className={css.tag}>{t('bed.sameFlow', { flow })}</p>
                <h3 className={css.day}>{name}</h3>
                {at ? (
                  <>
                    <p className={css.area}>{lower === null || time === 'then' ? t('lake.cm', { v: num(at.level) }) : against(lower)}</p>
                    <p>{time === 'then' ? t('bed.base') : t('bed.than', { when: span('then') })}</p>
                    <p className={css.small}>{t('bed.fromDays', { count: at.days })}</p>
                  </>
                ) : (
                  <p>{t('bed.unknown', { when: name })}</p>
                )}
              </section>
            </div>
          </div>
          <div className={own.time}>
            {flow !== RARE && (
              <>
                <button
                  type="button"
                  className={css.play}
                  aria-pressed={playing}
                  onClick={() => {
                    if (!playing && (typeof time !== 'number' || time >= last)) choose({ time: first });
                    setPlaying(!playing);
                  }}
                >
                  {t(playing ? 'lake.pause' : 'lake.play')}
                </button>
                <label className={own.year}>
                  <span>{t('bed.year')}</span>
                  <input type="range" min={first} max={last} value={typeof time === 'number' ? time : time === 'now' ? last : first} aria-valuetext={name} onChange={(e) => go({ time: Number(e.target.value) })} />
                  <span className={own.ends} aria-hidden="true">
                    <span>{first}</span>
                    <span>{last}</span>
                  </span>
                </label>
              </>
            )}
            <div className={css.presets}>
              {(['then', 'now'] as const).map((p) => (
                <button key={p} type="button" aria-pressed={time === p} onClick={() => go({ time: p })}>
                  {t(`bed.preset.${p}`, { when: span(p) })}
                </button>
              ))}
            </div>
          </div>
          <div className={css.notes}>
            {flow === RARE && <p>{t('bed.rare', { flow })}</p>}
            <p>
              <strong>{t('bed.calculated')}</strong> {t('bed.how')}
              {river.entity !== null && (
                <>
                  {' '}
                  <Link to={`/entities/${river.entity}`}>{t('bed.more')}</Link>
                </>
              )}
            </p>
            <details>
              <summary>{t('bed.about')}</summary>
              <p>{t('bed.picture')}</p>
              <p>
                {t('bed.zeros', { petanjci: num2(GAUGES.petanjci.zero, t('bed.point')), radgona: num2(GAUGES.radgona.zero, t('bed.point')) })} <a href={SOURCES.zeros.url}>{t('bed.zerosLink')}</a>
              </p>
              <p>
                {t('bed.older')} <a href={SOURCES.olderZero.url}>{t('bed.olderLink')}</a>
              </p>
              <p>{t('bed.missing')}</p>
              <p>{t('bed.lately')}</p>
            </details>
          </div>
          <Attribution credits={mura.attribution ?? []} />
        </>
      )}
    </div>
  );
}
const num2 = (v: number, point: string) => v.toFixed(2).replace('.', point);
