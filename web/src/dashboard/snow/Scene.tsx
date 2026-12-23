// The snow at the hut: a photograph in which it rises and sinks with the slider, against a pole with metres.
import { useCallback, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router';

import { Attribution } from '../../components/Attribution';
import { useWidth } from '../buoy/parts';
import css from '../lake/lake.module.css';
import { DAY, usualBySlot } from '../through/days';
import { Controls, usePlay } from '../through/play';
import { useStill } from '../through/still';
import { Timeline } from '../through/Timeline';
import { choose, useChosen, useSilentSince, winterSlot, type Snow } from './data';
import { Hut } from './Hut';
import { LEVELS, pace } from './pace';
import own from './snow.module.css';
import { useMeasured } from './weather';
import { useWords, winterName } from './words';

/** The place among the other years, in words: the lowest tenth, the lowest third, the middle, and so on. Like years count half. */
export function rankOf(value: number, others: readonly number[]): 'muchLess' | 'less' | 'about' | 'more' | 'muchMore' {
  const below = others.reduce((n, v) => n + (v < value ? 1 : v === value ? 0.5 : 0), 0) / Math.max(1, others.length);
  return below < 0.1 ? 'muchLess' : below < 1 / 3 ? 'less' : below <= 2 / 3 ? 'about' : below <= 0.9 ? 'more' : 'muchMore';
}

export function Scene({ snow }: { snow: Snow }) {
  const { t, lang, day, num, say } = useWords(snow);
  const { ref, width } = useWidth();
  const narrow = width > 0 && width < 760;
  const height = narrow ? Math.round(width * 0.92) : Math.min(600, Math.round(width * 0.52));
  const index = useChosen(snow);
  const still = useStill();
  const measured = useMeasured(snow);
  const value = snow.value(index);
  const fresh = snow.fresh[index] ?? null;
  const mean = snow.mean[index] ?? null;
  const usual = useMemo(() => usualBySlot(snow, winterSlot), [snow]);
  const marks = useMemo(() => {
    const by = [...snow.ranked].sort((a, b) => b.deepest - a.deepest);
    return { most: by[0], least: by.at(-1) };
  }, [snow]);
  const here = usual[winterSlot(snow.date(index))] ?? null;
  // Play from the last day shows the winter with the most snow, from its first month on
  // while it plays, the numbers change only as often as this device can follow; the picture glides by itself
  const told = useRef(0);
  const tell = useCallback(
    (i: number | null) => {
      const time = performance.now();
      if (i !== null && i < snow.today && time - told.current < LEVELS[pace.level]!.words) return;
      told.current = time;
      choose(i);
    },
    [snow],
  );
  const player = usePlay(snow, index, tell, marks.most ? marks.most.from + 60 : 0);
  const { playing } = player;
  const go = (i: number | null) => {
    told.current = 0;
    player.go(i);
  };
  const others = useMemo(() => {
    const d = snow.date(index);
    const out = [];
    for (let y = snow.date(0).getUTCFullYear(); y <= snow.date(snow.today).getUTCFullYear(); y++) {
      const i = snow.indexOf(Date.UTC(y, d.getUTCMonth(), d.getUTCDate()));
      const v = i === index || i > snow.today ? null : snow.value(i);
      if (v !== null) out.push(v);
    }
    return out;
  }, [snow, index]);
  const spread = useMemo(() => {
    if (others.length < 10) return null;
    const middle = others.reduce((a, b) => a + b, 0) / others.length;
    return { mean: middle, sd: Math.sqrt(others.reduce((a, b) => a + (b - middle) ** 2, 0) / (others.length - 1)) };
  }, [others]);
  const [opened] = useState(() => Date.now());
  const late = Math.floor((opened - snow.date(snow.today).getTime()) / DAY);
  const silent = useSilentSince(opened);
  const kind = value === null ? 'none' : index === snow.today ? 'last' : 'past';
  return (
    <div ref={ref}>
      {width > 0 && (
        <>
          <div className={css.scene} data-narrow={narrow || undefined}>
            <div className={css.picture} style={{ height }} data-depth={value ?? ''}>
              <Hut
                snow={snow}
                measured={measured}
                index={index}
                speed={playing ? player.speed : null}
                still={still}
                width={width}
                height={height}
                norms={usual}
                words={{
                  here: value === null ? null : t('lake.cm', { v: num(value) }),
                  usual: here && t(narrow ? 'snow.usualShort' : 'snow.usualIs', { v: num(here.middle) }),
                  than: here && value !== null && others.length ? t(`snow.than.${rankOf(value, others)}`) : null,
                  metre: (n) => t('snow.metre', { n }),
                }}
              />
              {value === null && <p className={css.unknown}>{t('snow.unknownLong')}</p>}
            </div>
            <div className={css.cards} aria-live={playing ? 'off' : 'polite'}>
              <section className={css.card} data-kind={index === snow.today ? 'today' : undefined}>
                <p className={css.tag}>{t(`snow.kind.${kind}`)}</p>
                <h3 className={css.day}>{day(index)}</h3>
                {value !== null && <p className={css.area}>{value === 0 ? t('snow.bareShort') : t('lake.cm', { v: num(value) })}</p>}
                {fresh !== null && value !== null && <p>{fresh > 0 ? t('snow.freshLong', { v: num(fresh) }) : t('snow.noFresh')}</p>}
                {mean !== null && <p>{t('snow.mean', { v: num(mean, 1) })}</p>}
              </section>
              {value !== null && here && (
                <section className={css.card}>
                  <p className={css.tag}>{t('snow.usualTitle')}</p>
                  <p>{here.high ? t('snow.usualRange', { low: num(here.low), middle: num(here.middle), high: num(here.high) }) : t('snow.usualNone')}</p>
                  <p>{t('snow.less', { n: others.filter((v) => v < value).length, of: others.length })}</p>
                </section>
              )}
            </div>
          </div>
          <p className={own.credit}>
            <a href="https://commons.wikimedia.org/wiki/File:Kredarica_2.jpg">{t('snow.photo')}</a>
          </p>
          <Controls days={snow} index={index} player={{ ...player, go }} />
          <Timeline
            days={snow}
            index={index}
            onChoose={go}
            say={say}
            label={t('snow.slider')}
            highest={700}
            gap={(from, to) => t('snow.gap', { from, to })}
            now={t('snow.last')}
          />
          <div className={css.presets}>
            <button type="button" onClick={() => go(null)} aria-pressed={index === snow.today}>{t('snow.preset.last', { day: day(snow.today, 'medium') })}</button>
            {marks.most && (
              <button type="button" onClick={() => go(marks.most!.on)} aria-pressed={index === marks.most.on}>
                {t('snow.preset.most', { day: day(marks.most.on, 'medium'), v: num(marks.most.deepest) })}
              </button>
            )}
            {marks.least && (
              <button type="button" onClick={() => go(marks.least!.on)} aria-pressed={index === marks.least.on}>
                {t('snow.preset.least', { winter: winterName(marks.least.year), v: num(marks.least.deepest) })}
              </button>
            )}
          </div>
          <div className={css.notes}>
            <p>
              <strong>{t('snow.measured')}</strong> {t('snow.lastIs', { day: day(snow.today) })}{late >= 4 && ` ${t('snow.behind', { n: late })}`}
              {snow.entity !== null && (
                <>
                  {' '}
                  <Link to={`/entities/${snow.entity}`}>{t('snow.more')}</Link>
                </>
              )}
            </p>
            {silent && (
              <p>
                {t('snow.silent', { time: new Intl.DateTimeFormat(lang === 'sl' ? 'sl-SI' : 'en-GB', { dateStyle: 'long', timeStyle: 'short', timeZone: 'Europe/Ljubljana' }).format(new Date(silent)) })}
              </p>
            )}
            <details>
              <summary>{t('snow.about')}</summary>
              <p>{t('snow.how')}</p>
              <p>{t('snow.zero')}</p>
              <p>{t('snow.poleNote')}</p>
              {spread && <p>{t('snow.spread', { mean: num(spread.mean), sd: num(spread.sd), n: others.length })}</p>}
              <p>{t('snow.sceneNote')}</p>
              <p>{t('snow.weatherNote')}</p>
              <p>{t('snow.noForecast')}</p>
            </details>
          </div>
          <Attribution credits={snow.raw.attribution ?? []} />
        </>
      )}
    </div>
  );
}
