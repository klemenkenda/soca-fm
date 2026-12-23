// The numbers behind the scene: both gauges year by year, and the two periods side by side at every flow.
import { Key, line, Plot, Table } from '../buoy/parts';
import css from '../lake/lake.module.css';
import own from './bed.module.css';
import { choose, FLOWS, GAUGES, PERIODS, RARE, SOURCES, useChosen, type Gauge, type Mura } from './data';
import { useWords } from './words';

const [LEFT, RIGHT, UP, DOWN, HIGH] = [46, 12, 14, 28, 330];
const [TOP, LOW] = [20, -100];
const COLOURS: Record<Gauge, string> = { petanjci: 'var(--field-water)', radgona: 'var(--field-mobility)' };
const BOTH = ['petanjci', 'radgona'] as const;
const y = (v: number) => UP + ((TOP - v) / (TOP - LOW)) * (HIGH - UP - DOWN);

export function Years({ mura }: { mura: Mura }) {
  const { t, num, span } = useWords();
  const chosen = useChosen();
  // at high water hardly a year has a number: then the picture stays with an ordinary day
  const flow = chosen.flow === RARE ? 200 : chosen.flow;
  const first = Math.min(mura.petanjci.firstYear, mura.radgona.firstYear);
  const last = Math.max(mura.petanjci.lastYear, mura.radgona.lastYear);
  const years = Array.from({ length: last - first + 1 }, (_, k) => first + k);
  const lines = BOTH.map((g) => {
    const then = mura[g].inPeriod(flow, 'then');
    return { g, values: years.map((year) => (then && mura[g].atFlow(flow, year)?.level != null ? Math.round(mura[g].atFlow(flow, year)!.level) - Math.round(then.level) : null)) };
  });
  const says = (k: number) => `${years[k]}: ${lines.map((l) => `${GAUGES[l.g].name} ${l.values[k] == null ? t('bed.noNumber') : `${num(l.values[k]!)} cm`}`).join(', ')}.`;
  return (
    <>
      <Plot
        height={HIGH}
        n={years.length}
        left={LEFT}
        right={RIGHT}
        label={t('bed.yearsLabel', { flow })}
        read={(k) => <p className={css.read}>{k === null ? t('bed.yearsSay', { flow, when: span('then') }) : says(k)}</p>}
      >
        {(width, at) => {
          const step = (width - LEFT - RIGHT) / years.length;
          const x = (year: number) => LEFT + (year - first + 0.5) * step;
          const here = at ?? (typeof chosen.time === 'number' ? chosen.time - first : null);
          return (
            <>
              {(['then', 'now'] as const).map((p) => (
                <g key={p}>
                  <rect x={x(PERIODS[p][0]) - step / 2} y={UP} width={step * 10} height={HIGH - UP - DOWN} className={own.period} />
                  <text x={x(PERIODS[p][0]) + step * 4.5} y={HIGH - DOWN - 7} textAnchor="middle">
                    {t(`bed.${p}`)}
                  </text>
                </g>
              ))}
              {[20, 0, -20, -40, -60, -80, -100].map((v) => (
                <g key={v}>
                  <path d={`M${LEFT} ${y(v)}H${width - RIGHT}`} className={css.rule} style={v === 0 ? { stroke: 'var(--line-strong)' } : undefined} />
                  <text x={LEFT - 6} y={y(v) + 4} textAnchor="end">
                    {num(v)}
                  </text>
                </g>
              ))}
              {years.filter((year) => year % (width < 460 ? 20 : 10) === 0).map((year) => (
                <text key={year} x={x(year)} y={HIGH - 8} textAnchor="middle">
                  {year}
                </text>
              ))}
              {here !== null && years[here] !== undefined && <path d={`M${x(years[here]!)} ${UP}V${HIGH - DOWN}`} className={css.cursor} />}
              {lines.map((l) => (
                <g key={l.g} style={{ color: COLOURS[l.g] }}>
                  <path d={line(l.values.map((v, k) => (v === null ? null : [x(years[k]!), y(v)])))} className={own.line} />
                  {l.values.map((v, k) => v !== null && <circle key={k} cx={x(years[k]!)} cy={y(v)} r={k === here ? 5 : 2.2} className={own.dot} onClick={() => l.g === 'petanjci' && choose({ flow, time: years[k]! })} />)}
                </g>
              ))}
            </>
          );
        }}
      </Plot>
      <Key items={BOTH.map((g) => ({ name: GAUGES[g].name, colour: COLOURS[g], kind: 'line' as const }))} />
      <div className={css.notes}>
        <p>{t('bed.steps')}</p>
      </div>
      <Table head={[t('bed.year'), ...BOTH.map((g) => `${GAUGES[g].name}, cm`)]} rows={years.map((year, k) => [year, ...lines.map((l) => (l.values[k] == null ? '–' : num(l.values[k]!)))])} />
    </>
  );
}

export function Periods({ mura }: { mura: Mura }) {
  const { t, num, span, against } = useWords();
  return (
    <>
      <div className={own.scroll}>
        <table className={own.periods}>
          <thead>
            <tr>
              <th scope="col">{t('bed.gauge')}</th>
              <th scope="col">{t('bed.flowHead')}</th>
              <th scope="col">{span('then')}</th>
              <th scope="col">{span('now')}</th>
              <th scope="col">{t('bed.changeHead')}</th>
            </tr>
          </thead>
          <tbody>
            {BOTH.flatMap((g) =>
              FLOWS.map((f, k) => {
                const [a, b, lower] = [mura[g].inPeriod(f, 'then'), mura[g].inPeriod(f, 'now'), mura[g].sunk(f)];
                return (
                  <tr key={g + f} data-first={k === 0 || undefined}>
                    <th scope="row">{GAUGES[g].name}</th>
                    <td>{f} m³/s</td>
                    <td>{a ? t('lake.cm', { v: num(a.level) }) : '–'}</td>
                    <td>{b ? t('lake.cm', { v: num(b.level) }) : '–'}</td>
                    <td>{lower === null ? '–' : <strong>{against(lower)}</strong>}</td>
                  </tr>
                );
              }),
            )}
          </tbody>
        </table>
      </div>
      <div className={css.notes}>
        <p>{t('bed.periodsNote')}</p>
        <p>
          <strong>{t('bed.study')}</strong> {t('bed.studySays', { from: SOURCES.study.from, to: SOURCES.study.to, mean: SOURCES.study.mean, most: SOURCES.study.most })} <a href={SOURCES.study.url}>{t('bed.studyLink')}</a>
        </p>
      </div>
    </>
  );
}
