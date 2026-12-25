import { useWords } from '../radiation/words';
import css from './battery.module.css';
import { choose, useChoice, type Grid } from './data';

/** The power of the battery and where it is connected: the same two questions with panels and without. */
export function Connection({ cases, size }: { cases: { hours: number; grid: Grid }[]; size: number }) {
  const { t, num } = useWords();
  const { hours, grid } = useChoice();
  const hoursOf = [...new Set(cases.map((c) => c.hours))].sort((a, b) => a - b);
  const grids = [...new Set(cases.map((c) => c.grid))];
  return (
    <>
      <label className={css.select}>
        {t('gridBattery.power')}
        <select value={hours} onChange={(e) => choose({ hours: Number(e.target.value) })}>
          {hoursOf.map((h) => <option key={h} value={h}>{t('gridBattery.powerOf', { h, kw: num(size / h) })}</option>)}
        </select>
      </label>
      <label className={css.select}>
        {t('gridBattery.grid')}
        <select value={grid} onChange={(e) => choose({ grid: grids.find((g) => g === e.target.value)! })}>
          {grids.map((g) => <option key={g} value={g}>{t(`gridBattery.grids.${g}`)}</option>)}
        </select>
        <small>{t(`gridBattery.gridNote.${grid}`)}{size > 1000 && ` ${t('gridBattery.operator')}`}</small>
      </label>
    </>
  ); // prettier-ignore
}
