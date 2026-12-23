// A busy day of the past on the situation board (D-165): 4 August 2023, the floods, in about two minutes. The board is
// the real one, `BoardPicture`, with the same rules; only the data and the clock are those of that day. A line and a
// frame say so the whole time, and the live board comes back by itself, at once when something grave happens. Nothing
// is sent, written or sounded.
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useDemoDay, useMapBase } from '../../../api/queries';
import { dateFormat, formatClock } from '../../../format';
import { BoardPicture } from '../../../pages/Board';
import { ClockFace } from '../ClockFace';
import { useBoard, useLive } from '../live';
import css from './demo.module.css';
import { alertsOf, DAY_MIN, DAY_S, END_S, eventsOf, expectedOf, lastDay, LIMIT_MS, minuteAt, secondAt } from './run';
import { useGuard } from './useGuard';

/** The board is drawn anew for so many minutes of that day; the clock runs on between. */
const STEP = 10;

export default function Demo({ day: asked, problem, onEnd }: { day: string; problem: string | null; onEnd: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  useGuard(useLive(lang), problem, onEnd);
  const { data: day, isError } = useDemoDay(asked);
  const { data: base } = useMapBase();

  // ---------------------------------------------------------------- the run
  const [playing, setPlaying] = useState(true);
  const [minute, setMinute] = useState(0);
  const seconds = useRef(0);
  useEffect(() => {
    if (!day || !playing) return;
    let last = performance.now();
    let frame = requestAnimationFrame(function run(now) {
      // a screen that was hidden goes on where it was
      seconds.current += Math.min(250, now - last) / 1000;
      last = now;
      setMinute(Math.floor(minuteAt(seconds.current)));
      if (seconds.current >= DAY_S + END_S) onEnd();
      else frame = requestAnimationFrame(run);
    });
    return () => cancelAnimationFrame(frame);
  }, [day, playing, onEnd]);

  // back by itself, also when it was paused and forgotten; without its data there is nothing to show
  useEffect(() => {
    const timer = window.setTimeout(onEnd, LIMIT_MS);
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onEnd();
    window.addEventListener('keydown', key);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('keydown', key);
    };
  }, [onEnd]);
  useEffect(() => {
    if (isError) onEnd();
  }, [isError, onEnd]);

  // ---------------------------------------------------------------- the day, given to the board as the present is
  const start = day ? Date.parse(day.start) : 0;
  const now = start + Math.floor(minute / STEP) * STEP * 60_000;
  const all = useMemo(() => (day ? eventsOf(day) : []), [day]);
  const events = useMemo(() => lastDay(all, now), [all, now]);
  const alerts = useMemo(() => (day ? alertsOf(day) : []), [day]);
  const known = day ? day.expected.filter((e) => e.minute <= minute).length : 0;
  const expected = useMemo(() => (day && known ? expectedOf(day, minute) : []), [day, known]); // eslint-disable-line react-hooks/exhaustive-deps -- anew only when another is known
  const board = useBoard({ now, base, alerts, expected, events, daily: true });

  const date = dateFormat(lang, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${asked}T00:00Z`));
  const clock = formatClock(start + Math.min(minute, DAY_MIN - 1) * 60_000, lang);
  const time = minute >= DAY_MIN ? '24:00' : clock.time.slice(0, 5);

  return (
    <>
      <BoardPicture data={board} clock={day && <ClockFace time={time} day={clock.day} under={t('board.demo.clock')} />} />
      <div className={css.frame} data-demo />
      <p className={css.band} role="status">
        {t('board.demo.band', { date })}
      </p>
      <div className={css.controls}>
        <button type="button" onClick={() => setPlaying(!playing)}>
          {t(playing ? 'board.demo.pause' : 'board.demo.play')}
        </button>
        <input
          type="range"
          min={0}
          max={DAY_MIN}
          step={STEP}
          value={minute}
          aria-label={t('board.demo.time')}
          aria-valuetext={time}
          onChange={(e) => {
            seconds.current = secondAt(Number(e.target.value));
            setMinute(Number(e.target.value));
          }}
        />
        <button type="button" onClick={onEnd}>
          {t('board.demo.back')}
        </button>
        <details>
          <summary>{t('board.demo.about')}</summary>
          <div>
            <p>{t('board.demo.what')}</p>
            <p>{t('board.demo.levels')}</p>
            <p>{t('board.demo.missing')}</p>
            <p>{t('board.demo.model')}</p>
            <p>{[...new Set((day?.attribution ?? []).map((c) => c.attribution))].join('; ')}</p>
          </div>
        </details>
      </div>
    </>
  );
}
