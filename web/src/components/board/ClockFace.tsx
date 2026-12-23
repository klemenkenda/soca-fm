import css from './board.module.css';

/** The clock of the board: the time, the day, and a line below them. */
export function ClockFace({ time, day, under }: { time: string; day: string; under?: string | null }) {
  return (
    <div className={css.clock}>
      <time>{time}</time>
      <span>{day}</span>
      {under && <span className={css.loaded}>{under}</span>}
    </div>
  );
}
