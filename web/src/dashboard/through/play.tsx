// Play: the days go by, at the pace that was chosen, and slowly where they are a forecast.
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import board from '../dashboard.module.css';
import css from '../lake/lake.module.css';
import { yearsOn, type Days } from './days';

export const SPEEDS = [7, 30, 120];
/** Days a second from today on: slow enough to see each day of a forecast. */
const AHEAD = 1;

export function usePlay(days: Days, index: number, choose: (i: number | null) => void, from: number) {
  const [playing, setPlaying] = useState<'years' | 'ahead' | null>(null);
  const [speed, setSpeed] = useState(SPEEDS[1]!);
  // the next page begins with today again
  useEffect(() => () => choose(null), [choose]);
  const now = useRef(index);
  useEffect(() => {
    now.current = index;
  }, [index]);
  useEffect(() => {
    if (!playing) return;
    let [frame, last, rest] = [0, performance.now(), 0];
    const step = (time: number) => {
      const i = now.current;
      // years without a value go by faster: there is nothing to see in them, but they are not left out
      rest += (Math.min(100, time - last) / 1000) * (i >= days.today ? AHEAD : speed * (days.value(i) === null ? 6 : 1));
      last = time;
      let by = Math.floor(rest);
      if (by > 0) {
        rest -= by;
        // nothing of today is left over for the days ahead
        if (i < days.today && i + by >= days.today) [by, rest] = [days.today - i, 0];
        now.current = Math.min(days.end, i + by);
        choose(now.current);
      }
      if (i + by >= days.end) setPlaying(null);
      else frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, speed, days, choose]);
  return {
    playing,
    speed,
    setSpeed,
    go: (i: number | null) => {
      setPlaying(null);
      choose(i);
    },
    play: () => {
      // from today there is little or nowhere to go: it begins before something worth seeing
      if (playing !== 'years' && index >= days.today) choose(Math.max(0, from));
      setPlaying(playing === 'years' ? null : 'years');
    },
    playAhead: () => {
      // from today on, or on from where it was stopped
      if (playing !== 'ahead' && (index <= days.today || index >= days.end)) choose(null);
      setPlaying(playing === 'ahead' ? null : 'ahead');
    },
  };
}

const Sign = ({ pause }: { pause: boolean }) => (
  <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
    <path d={pause ? 'M5 3h4v14H5zM11 3h4v14h-4z' : 'M5 2.500 17 10 5 17.500z'} fill="currentColor" />
  </svg>
);

/** Play, its speeds, and the steps by a day and a year. */
export function Controls({ days, index, player }: { days: Days; index: number; player: ReturnType<typeof usePlay> }) {
  const { t } = useTranslation();
  const { playing, speed, setSpeed, go, play, playAhead } = player;
  return (
    <div className={css.controls}>
      <button type="button" className={css.play} onClick={play} aria-pressed={playing === 'years'}>
        <Sign pause={playing === 'years'} />
        {t(playing === 'years' ? 'lake.pause' : 'lake.play')}
      </button>
      {days.end > days.today && (
        <button type="button" className={css.play} data-ahead onClick={playAhead} aria-pressed={playing === 'ahead'}>
          <Sign pause={playing === 'ahead'} />
          {t(playing === 'ahead' ? 'lake.pause' : 'lake.playAhead')}
        </button>
      )}
      <div className={board.segment} role="group" aria-label={t('lake.speed')}>
        {SPEEDS.map((s) => (
          <button key={s} type="button" aria-pressed={speed === s} onClick={() => setSpeed(s)}>
            {t(`lake.speeds.${s}`)}
          </button>
        ))}
      </div>
      <div className={css.steps} role="group" aria-label={t('lake.step')}>
        <button type="button" onClick={() => go(yearsOn(days, index, -1))}>{t('lake.yearBack')}</button>
        <button type="button" onClick={() => go(Math.max(0, index - 1))}>{t('lake.dayBack')}</button>
        <button type="button" onClick={() => go(Math.min(days.end, index + 1))}>{t('lake.dayOn')}</button>
        <button type="button" onClick={() => go(yearsOn(days, index, 1))}>{t('lake.yearOn')}</button>
      </div>
    </div>
  );
}
