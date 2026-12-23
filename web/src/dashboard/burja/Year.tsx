// When in the year the burja blows: all storms by the month in which they began.
import { useMemo } from 'react';

import { Answer } from '../../components/states';
import { useWidth } from '../buoy/parts';
import shared from '../radiation/radiation.module.css';
import { useWords } from '../radiation/words';
import css from './burja.module.css';
import { months, useStorms, type Storm } from './data';

export function Year() {
  return <Answer query={useStorms()}>{(d) => d.first && d.last && <Months storms={d.storms} first={d.first} last={d.last} />}</Answer>;
}

function Months({ storms, first, last }: { storms: readonly Storm[]; first: string; last: string }) {
  const { t, num, month } = useWords();
  const { ref, width } = useWidth();
  // from July to June, so that the winter stays in one piece
  const counts = useMemo(() => {
    const all = months(storms, first, last);
    return Array.from({ length: 12 }, (_, i) => ({ month: (i + 6) % 12, n: all[(i + 6) % 12]! }));
  }, [storms, first, last]);
  const most = Math.max(0.1, ...counts.map((c) => c.n));
  const cell = Math.max(0, width - 4) / 12;
  const year = counts.reduce((a, c) => a + c.n, 0);
  const cold = counts.filter((c) => c.month >= 9 || c.month <= 2).reduce((a, c) => a + c.n, 0);
  return (
    <div ref={ref} className={css.all} style={{ marginTop: 0 }}>
      <p className={shared.lead}>{t('burja.year.text', { cold: num(cold), all: num(year) })}</p>
      {width > 0 && (
        <svg width={width} height={210} role="img" aria-label={t('burja.year.label')} style={{ cursor: 'default' }}>
          {counts.map((c, i) => {
            const h = (c.n / most) * 150;
            const name = month(Date.UTC(2026, c.month, 15));
            return (
              <g key={c.month}>
                <rect x={i * cell + cell * 0.14} width={cell * 0.72} y={180 - h} height={h} rx={Math.min(4, h / 2)} className={css.bar} />
                <text x={(i + 0.5) * cell} y={174 - h} textAnchor="middle" className={css.value}>
                  {num(c.n, 1)}
                </text>
                <text x={(i + 0.5) * cell} y={198} textAnchor="middle">
                  {width < 500 ? name.slice(0, 3) : name}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}
