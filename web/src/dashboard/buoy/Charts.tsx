// The pictures beside the drawing: the current by depth and time, the year, the layers, the roses, the storms.
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../components/Attribution';
import { Answer, NoData } from '../../components/states';
import { formatDay, formatNumber, formatShown, formatTime, shownValues } from '../../format';
import css from './buoy.module.css';
import { columns, DAY, DEPTHS, lastDays, layering, meanFlow, point, rose, SECTORS, slotOf, storms, useSea, useValues, usual, YEARS_MIN, SINCE, type Buoy, type Row } from './data';
import { dateName, Key, line, monthName, Plot, Table, ticks, useWidth } from './parts';

function useWords() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const points = t('buoy.points').split(',');
  const fine = t('buoy.points16').split(',');
  return { t, lang, say: (v: number, digits = 1) => formatNumber(v, lang, digits), toward: (deg: number) => points[point(deg)]!, sector: (i: number) => fine[i]! };
}

// ------------------------------------------------------------------ the current by depth and time
const SPEEDS = [5, 10, 15, 20, 30];
const speedClass = (v: number) => SPEEDS.filter((s) => v >= s).length;
const BANDS: [number, number][] = [[2, 7], [8, 13], [14, 19]];

export function Currents({ buoy }: { buoy: Buoy }) {
  const range = lastDays(buoy, 'current_e_2m_cms', 7);
  const names = DEPTHS.flatMap((d) => [`current_e_${d}m_cms`, `current_n_${d}m_cms`]);
  const query = useValues(buoy, range ? names : [], range ?? { start: SINCE }, 'raw');
  if (!range) return <NoData />;
  return (
    <Answer query={query} isEmpty={(d) => d.rows.size === 0}>
      {(d) => (
        <>
          <CurrentsDrawn rows={d.rows} />
          <Attribution credits={d.attribution} />
        </>
      )}
    </Answer>
  );
}

function CurrentsDrawn({ rows }: { rows: Map<string, Row> }) {
  const { t, lang, say, toward } = useWords();
  const hours = useMemo(() => columns(rows), [rows]);
  const parts = useMemo(() => columns(rows, 6 * 3_600_000), [rows]);
  const days = useMemo(() => columns(rows, DAY), [rows]);
  const first = hours[0]?.at ?? 0;
  const n = hours.length ? (hours.at(-1)!.at - first) / 3_600_000 + 1 : 0;
  const by = useMemo(() => new Map(hours.map((h) => [(h.at - first) / 3_600_000, h])), [hours, first]);
  if (!n) return <NoData />;
  const cell = 13;
  const left = 44;
  const bottom = 6 + DEPTHS.length * cell;
  const bandOf = (c: (typeof hours)[number], [a, b]: [number, number]) => meanFlow(c.flows.slice(a - 2, b - 1));
  const span = { from: formatDay(first, lang), to: formatDay(hours.at(-1)!.at, lang) };
  return (
    <>
      <Plot
        height={bottom + 104}
        n={n}
        left={left}
        right={6}
        label={t('buoy.currentsText', span)}
        read={(at) => {
          const c = at === null ? undefined : by.get(at);
          if (!c) return <span>{t('buoy.currentsWhole', span)}</span>;
          return (
            <span>
              <strong>{formatTime(c.at, lang)}</strong>{' '}
              {BANDS.map((band) => {
                const f = bandOf(c, band);
                return f ? `${band[0]}–${band[1]} m: ${say(f.speed, 0)} cm/s ${toward(f.to)}` : '';
              }).filter(Boolean).join(' · ')}
            </span>
          );
        }}
      >
        {(width, at) => {
          const w = (width - left - 6) / n;
          const paths = Array.from({ length: SPEEDS.length + 1 }, () => '');
          by.forEach((h, i) =>
            h.flows.forEach((f, j) => {
              if (f) paths[speedClass(f.speed)] += `M${(left + i * w).toFixed(1)} ${6 + j * cell}h${(w + 0.4).toFixed(1)}v${cell - 0.6}h${-(w + 0.4).toFixed(1)}Z`;
            }),
          );
          const midnights = Array.from({ length: n }, (_, i) => i).filter((i) => (first / 3_600_000 + i) % 24 === 0);
          const room = midnights.length ? (24 * w) : 0;
          return (
            <>
              {paths.map((d, i) => (
                <path key={i} d={d} fill={`var(--seq-${i + 1})`} />
              ))}
              {[2, 5, 10, 15, 19].map((d) => (
                <text key={d} x={left - 8} y={6 + (d - 2) * cell + 10.5} textAnchor="end">
                  {d} m
                </text>
              ))}
              {/* the direction, for three layers: an arrow for six hours, north up */}
              {BANDS.map((band, row) => (
                <g key={band[0]} transform={`translate(0 ${bottom + 20 + row * 24})`}>
                  <text x={left - 8} y="4" textAnchor="end">
                    {band[0]}–{band[1]}
                  </text>
                  {parts.map((c) => {
                    const f = bandOf(c, band);
                    const x = left + ((c.at - first) / 3_600_000 + 3) * w;
                    return f && x > left && x < width - 6 ? (
                      <path key={c.at} className={css.arrow} data-strong={f.speed >= 10 || undefined} d="M0 8V-6M-3.5 -2.5 0 -7.5 3.5 -2.5" transform={`translate(${x.toFixed(1)} 0) rotate(${f.to.toFixed(0)})`} />
                    ) : null;
                  })}
                </g>
              ))}
              {midnights.map((i) => (
                <g key={i}>
                  <path className={css.rule} d={`M${left + i * w} 6V${bottom + 82}`} />
                  {left + i * w + Math.min(room, 50) < width && (
                    <text x={left + i * w + 4} y={bottom + 98}>
                      {new Intl.DateTimeFormat(lang === 'sl' ? 'sl-SI' : 'en-GB', { day: 'numeric', month: 'numeric', timeZone: 'UTC' }).format(first + i * 3_600_000)}
                    </text>
                  )}
                </g>
              ))}
              {at !== null && <path className={css.cursor} d={`M${left + (at + 0.5) * w} 6V${bottom + 82}`} />}
            </>
          );
        }}
      </Plot>
      <Key
        items={['', ...SPEEDS].map((from, i) => ({
          name: i === 0 ? `< ${SPEEDS[0]}` : i === SPEEDS.length ? `≥ ${from} cm/s` : `${from}–${SPEEDS[i]}`,
          colour: `var(--seq-${i + 1})`,
        }))}
      />
      <p className={css.note}>{t('buoy.currentsNote')}</p>
      <Table
        head={[t('buoy.date'), ...BANDS.map((b) => `${b[0]}–${b[1]} m`)]}
        rows={days.map((c) => [
          formatDay(c.at, lang),
          ...BANDS.map((b) => {
            const f = bandOf(c, b);
            return f ? `${say(f.speed)} cm/s, ${toward(f.to)}` : '–';
          }),
        ])}
      />
    </>
  );
}

// ------------------------------------------------------------------ the year of the sea
export function Year({ buoy }: { buoy: Buoy }) {
  const sea = useSea(buoy);
  return (
    <Answer query={sea} isEmpty={(d) => !d.rows.get('sea_temp_3m_c')}>
      {(d) => (
        <>
          <YearDrawn row={d.rows.get('sea_temp_3m_c')!} />
          <Attribution credits={d.attribution} />
        </>
      )}
    </Answer>
  );
}

function YearDrawn({ row }: { row: Row }) {
  const { t, lang, say } = useWords();
  const year = row.ts.at(-1)!.slice(0, 4);
  const from = row.ts[0]!.slice(0, 4);
  const normal = useMemo(() => usual(row, year), [row, year]);
  const now = useMemo(() => {
    const out: (number | null)[] = Array.from({ length: 366 }, () => null);
    row.ts.forEach((ts, i) => {
      if (ts.startsWith(year)) out[slotOf(ts)] = row.value[i] ?? null;
    });
    return out;
  }, [row, year]);
  const days = row.ts.flatMap((ts, i) => (row.value[i] == null ? [] : [{ ts, v: row.value[i] }]));
  const warmest = days.reduce((a, b) => (b.v > a.v ? b : a));
  const coldest = days.reduce((a, b) => (b.v < a.v ? b : a));
  const years = Math.max(...normal.map((u) => u?.years ?? 0));
  const band = years >= YEARS_MIN;
  const low = Math.floor(coldest.v) - 1;
  const high = Math.ceil(warmest.v) + 1;
  const H = 300;
  const top = 10;
  const left = 34;
  const right = 8;
  const y = (v: number) => top + ((high - v) / (high - low)) * (H - top - 26);
  return (
    <>
      <Plot
        height={H}
        n={366}
        left={left}
        right={right}
        label={t('buoy.yearText', { year, warm: say(warmest.v), warmDay: formatDay(warmest.ts, lang), cold: say(coldest.v), coldDay: formatDay(coldest.ts, lang) })}
        read={(at) => {
          if (at === null)
            return <span>{t('buoy.yearWhole', { warm: say(warmest.v), warmDay: formatDay(warmest.ts, lang), cold: say(coldest.v), coldDay: formatDay(coldest.ts, lang) })}</span>;
          const u = normal[at];
          const v = now[at];
          return (
            <span>
              <strong>{dateName(at, lang)}</strong> {v != null && `${year}: ${say(v)} °C`}
              {band && u && ` · ${t('buoy.usually', { v: say(u.middle), low: say(u.low), high: say(u.high) })}`}
            </span>
          );
        }}
      >
        {(width, at) => {
          const x = (slot: number) => left + ((slot + 0.5) / 366) * (width - left - right);
          const edge = (k: 'low' | 'high') => normal.map((u, i): [number, number] | null => (u ? [x(i), y(u[k])] : null)).filter((p) => p !== null);
          const now0 = now.findLastIndex((v) => v !== null);
          return (
            <>
              {ticks(low, high).map((v) => (
                <g key={v}>
                  <path className={css.rule} d={`M${left} ${y(v)}H${width - right}`} />
                  <text x={left - 7} y={y(v) + 4} textAnchor="end">
                    {v}°
                  </text>
                </g>
              ))}
              {Array.from({ length: 12 }, (_, m) => (
                <text key={m} x={x(m * 30.5 + 15)} y={H - 6} textAnchor="middle">
                  {width > 520 || m % 2 === 0 ? monthName(m, lang) : ''}
                </text>
              ))}
              {band && <path d={`${line(edge('high'))}${line(edge('low').reverse()).replace('M', 'L')}Z`} fill="var(--field-water)" opacity="0.2" />}
              {band && <path d={line(normal.map((u, i) => (u ? [x(i), y(u.middle)] : null)))} fill="none" stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="4 4" />}
              <path d={line(now.map((v, i) => (v === null ? null : [x(i), y(v)])))} fill="none" stroke="var(--cat-2)" strokeWidth="2.5" strokeLinejoin="round" />
              {now0 >= 0 && <circle cx={x(now0)} cy={y(now[now0]!)} r="5" fill="var(--cat-2)" stroke="var(--panel)" strokeWidth="2" />}
              {at !== null && <path className={css.cursor} d={`M${x(at)} ${top}V${H - 26}`} />}
            </>
          );
        }}
      </Plot>
      <Key
        items={[
          { name: year, colour: 'var(--cat-2)', kind: 'line' },
          ...(band
            ? [
                { name: t('buoy.middle'), colour: 'repeating-linear-gradient(90deg, var(--muted) 0 4px, transparent 4px 8px)', kind: 'line' as const },
                { name: t('buoy.span', { from, to: String(Number(year) - 1) }), colour: 'color-mix(in srgb, var(--field-water) 22%, transparent)' },
              ]
            : []),
        ]}
      />
      <p className={css.note}>{band ? t('buoy.yearNote') : t('buoy.fewYears', { day: formatDay(row.ts[0]!, lang) })}</p>
      <Table
        head={[t('buoy.date'), year, ...(band ? [t('buoy.middle'), t('buoy.lowest'), t('buoy.highestValue')] : [])]}
        rows={Array.from({ length: 12 }, (_, m) => {
          const slot = slotOf(`2024-${String(m + 1).padStart(2, '0')}-15`);
          const u = normal[slot];
          const v = now[slot];
          return [dateName(slot, lang), v == null ? '–' : `${say(v)} °C`, ...(band ? [u?.middle, u?.low, u?.high].map((n) => (n == null ? '–' : `${say(n)} °C`)) : [])];
        })}
      />
    </>
  );
}

// ------------------------------------------------------------------ surface over bottom, and the oxygen below
export function Layers({ buoy }: { buoy: Buoy }) {
  const sea = useSea(buoy);
  return (
    <Answer query={sea} isEmpty={(d) => !d.rows.get('sea_temp_bottom_c')}>
      {(d) => (
        <>
          <LayersDrawn rows={d.rows} />
          <Attribution credits={d.attribution} />
        </>
      )}
    </Answer>
  );
}

function LayersDrawn({ rows }: { rows: Map<string, Row> }) {
  const { t, lang, say } = useWords();
  const oxygenRow = rows.get('dissolved_oxygen_mgl');
  const end = Math.max(...[...rows.values()].map((r) => Date.parse(r.ts.at(-1)!)));
  const N = 366;
  const start = end - (N - 1) * DAY;
  const { by, air } = useMemo(() => {
    const empty = <T,>(): (T | null)[] => Array.from({ length: N }, () => null);
    const by = empty<ReturnType<typeof layering>[number]>();
    const air = empty<number>();
    const at = (ts: string) => Math.round((Date.parse(ts) - start) / DAY);
    for (const l of layering(rows.get('sea_temp_3m_c'), rows.get('sea_temp_bottom_c'))) if (at(l.ts) >= 0) by[at(l.ts)] = l;
    oxygenRow?.ts.forEach((ts, i) => {
      if (at(ts) >= 0) air[at(ts)] = oxygenRow.value[i] ?? null;
    });
    return { by, air };
  }, [rows, oxygenRow, start]);
  const have = by.filter((b) => b !== null);
  if (!have.length) return <NoData />;
  const most = have.reduce((a, b) => (b.by > a.by ? b : a));
  const least = air.reduce<number>((a, v, i) => (v !== null && (a < 0 || v < air[a]!) ? i : a), -1);
  const high = Math.ceil(most.by) + 1;
  const low = Math.min(-2, Math.floor(Math.min(...have.map((b) => b.by))));
  const [T1, H1, T2, H2] = [22, 150, 214, 96];
  const y = (v: number) => T1 + ((high - v) / (high - low)) * H1;
  const topO = Math.ceil(Math.max(8, ...air.map((v) => v ?? 0)));
  const o = (v: number) => T2 + ((topO - v) / topO) * H2;
  const left = 34;
  const day = (i: number) => formatDay(start + i * DAY, lang);
  const words = t('buoy.layersWhole', { by: say(most.by), day: formatDay(most.ts, lang) }) + (least >= 0 ? ` ${t('buoy.oxygenLow', { v: say(air[least]!), day: day(least) })}` : '');
  const months = Array.from({ length: 13 }, (_, i) => Date.UTC(new Date(start).getUTCFullYear(), new Date(start).getUTCMonth() + 1 + i, 1)).filter((m) => m < end);
  return (
    <>
      <Plot
        height={T2 + H2 + 24}
        n={N}
        left={left}
        right={8}
        label={words}
        read={(at) =>
          at === null ? (
            <span>{words}</span>
          ) : (
            <span>
              <strong>{day(at)}</strong> {by[at] && t('buoy.both', { top: say(by[at].top), bottom: say(by[at].bottom) })}
              {air[at] != null && ` · ${t('buoy.oxygenIs', { v: say(air[at]) })}`}
            </span>
          )
        }
      >
        {(width, at) => {
          const w = (width - left - 8) / N;
          const x = (i: number) => left + (i + 0.5) * w;
          const bars = (warm: boolean) => by.map((b, i) => (b && b.by >= 0 === warm ? `M${(left + i * w).toFixed(1)} ${y(0).toFixed(1)}V${y(b.by).toFixed(1)}h${(w + 0.3).toFixed(1)}V${y(0).toFixed(1)}Z` : '')).join('');
          return (
            <>
              <text className={css.panelTitle} x={left} y="12">
                {t('buoy.difference')}
              </text>
              {ticks(low, high, 5).map((v) => (
                <g key={v}>
                  <path className={css.rule} data-zero={v === 0 || undefined} d={`M${left} ${y(v)}H${width - 8}`} />
                  <text x={left - 7} y={y(v) + 4} textAnchor="end">
                    {v > 0 ? `+${v}` : v}
                  </text>
                </g>
              ))}
              <path d={bars(true)} fill="var(--div-6)" />
              <path d={bars(false)} fill="var(--div-2)" />
              <text className={css.panelTitle} x={left} y={T2 - 10}>
                {t('buoy.oxygenTitle')}
              </text>
              {ticks(0, topO, 4).map((v) => (
                <g key={v}>
                  <path className={css.rule} d={`M${left} ${o(v)}H${width - 8}`} />
                  <text x={left - 7} y={o(v) + 4} textAnchor="end">
                    {v}
                  </text>
                </g>
              ))}
              <path d={line(air.map((v, i) => (v === null ? null : [x(i), o(v)])))} fill="none" stroke="var(--cat-3)" strokeWidth="2" strokeLinejoin="round" />
              {months.map((m, i) => (
                <text key={m} x={x((m - start) / DAY + 14)} y={T2 + H2 + 18} textAnchor="middle">
                  {(width > 520 || i % 2 === 0) && x((m - start) / DAY + 14) < width - 12 ? monthName(new Date(m).getUTCMonth(), lang) : ''}
                </text>
              ))}
              {at !== null && <path className={css.cursor} d={`M${x(at)} ${T1}V${T2 + H2}`} />}
            </>
          );
        }}
      </Plot>
      <p className={css.note}>{t('buoy.layersNote')}</p>
      <Table
        head={[t('buoy.date'), t('buoy.at3'), t('buoy.at22'), t('buoy.oxygen')]}
        rows={months.map((m) => {
          const i = Math.round((m - start) / DAY);
          return [day(i), by[i] ? `${say(by[i].top)} °C` : '–', by[i] ? `${say(by[i].bottom)} °C` : '–', air[i] != null ? `${say(air[i])} mg/l` : '–'];
        })}
      />
    </>
  );
}

// ------------------------------------------------------------------ where wind and waves come from
/** km/h */
const WIND_EDGES = [10, 20, 35, 50];
const WAVE_EDGES = [0.2, 0.5, 1, 1.5];

const inKmh = (row: Row | undefined): Row | undefined => row && { ...row, value: shownValues(row.value, 'm/s') };

export function Roses({ buoy }: { buoy: Buoy }) {
  const range = lastDays(buoy, 'wind_speed_ms', 365);
  const names = ['wind_speed_ms', 'wind_dir_deg', 'wave_height_mean_m', 'wave_dir_mean_deg'];
  const query = useValues(buoy, range ? names : [], range ?? { start: SINCE }, 'raw');
  const { t, lang } = useWords();
  if (!range) return <NoData />;
  return (
    <Answer query={query} isEmpty={(d) => d.rows.size === 0}>
      {({ rows, attribution }) => (
        <>
          <p className={css.read}>{t('buoy.roseWhole', { from: formatDay(range.start, lang), to: formatDay(range.end, lang) })}</p>
          <div className={css.roses}>
            <Rose title={t('buoy.windRose')} size={inKmh(rows.get('wind_speed_ms'))} from={rows.get('wind_dir_deg')} edges={WIND_EDGES} unit="km/h" ramp="wind" named />
            <Rose title={t('buoy.waveRose')} size={rows.get('wave_height_mean_m')} from={rows.get('wave_dir_mean_deg')} edges={WAVE_EDGES} unit="m" ramp="seq" />
          </div>
          <p className={css.note}>{t('buoy.roseNote')}</p>
          <Attribution credits={attribution} />
        </>
      )}
    </Answer>
  );
}

function Rose({ title, size, from, edges, unit, ramp, named }: { title: string; size: Row | undefined; from: Row | undefined; edges: number[]; unit: string; ramp: string; named?: boolean }) {
  const { t, say, toward, sector, lang } = useWords();
  const { shares, n } = useMemo(() => rose(size, from, edges), [size, from, edges]);
  if (!n) return null;
  const sums = shares.map((s) => s.reduce((a, b) => a + b, 0));
  const most = Math.max(...sums);
  const rings = ticks(0, most * 100, 3).filter((v) => v > 0);
  const R = 118;
  const scale = R / most;
  const at = (deg: number, r: number) => `${(r * Math.sin((deg * Math.PI) / 180)).toFixed(1)} ${(-r * Math.cos((deg * Math.PI) / 180)).toFixed(1)}`;
  const petal = (i: number, r0: number, r1: number) => {
    const mid = (i * 360) / SECTORS;
    const [a, b] = [mid - 9.5, mid + 9.5];
    return `M${at(a, r0)}L${at(a, r1)}A${r1} ${r1} 0 0 1 ${at(b, r1)}L${at(b, r0)}A${r0} ${r0} 0 0 0 ${at(a, r0)}Z`;
  };
  const colour = (c: number) => `var(--${ramp}-${c + 2})`;
  const word = (c: number) => (c === 0 ? `< ${say(edges[0]!)}` : c === edges.length ? `≥ ${say(edges[c - 1]!)} ${unit}` : `${say(edges[c - 1]!)}–${say(edges[c]!)}`);
  const first = sums.indexOf(most);
  const whole = t('buoy.roseText', { title, point: sector(first), share: say(most * 100, 0), last: formatDay(size!.ts.at(-1)!, lang) });
  return (
    <figure className={css.rose}>
      <figcaption>{title}</figcaption>
      <svg viewBox="-170 -150 340 300" role="img" aria-label={whole}>
        {rings.map((v) => (
          <g key={v}>
            <circle className={css.ring} r={(v / 100) * scale} />
          </g>
        ))}
        {named &&
          (['burja', 'jugo'] as const).map((name) => {
            const [a, b] = name === 'burja' ? [22, 90] : [112, 180];
            return (
              <g key={name}>
                <path className={css.named} d={`M${at(a, R + 8)}A${R + 8} ${R + 8} 0 0 1 ${at(b, R + 8)}`} />
                <text className={css.name} x={(R + 14) * Math.sin((((a + b) / 2) * Math.PI) / 180)} y={-(R + 14) * Math.cos((((a + b) / 2) * Math.PI) / 180) + 4}>
                  {name}
                </text>
              </g>
            );
          })}
        {shares.map((classes, i) => {
          let r = 0;
          return classes.map((share, c) => {
            const r0 = r;
            r += share * scale;
            return share > 0 ? (
              <path key={`${i}-${c}`} d={petal(i, r0, r)} fill={colour(c)} stroke="var(--panel)" strokeWidth="0.8">
                <title>{`${sector(i)} · ${word(c)}: ${say(share * 100)} %`}</title>
              </path>
            ) : null;
          });
        })}
        {rings.map((v) => (
          <text key={v} className={css.ringText} x="3" y={-(v / 100) * scale - 3}>
            {v} %
          </text>
        ))}
        {[0, 90, 180, 270].map((d) => (
          <text key={d} x={(R + 22) * Math.sin((d * Math.PI) / 180) * (named && d === 90 ? 1.16 : 1)} y={-(R + 20) * Math.cos((d * Math.PI) / 180) + 4} textAnchor="middle" className={css.wind4}>
            {toward(d)}
          </text>
        ))}
      </svg>
      <Key items={edges.concat(0).map((_, c) => ({ name: word(c), colour: colour(c) }))} />
      <p className={css.note}>{whole}</p>
    </figure>
  );
}

// ------------------------------------------------------------------ the highest waves
export function Storms({ buoy }: { buoy: Buoy }) {
  const query = useValues(buoy, ['wave_height_max_m', 'wind_speed_ms'], { start: SINCE }, '1d');
  return (
    <Answer query={query} isEmpty={(d) => !d.rows.get('wave_height_max_m')}>
      {(d) => (
        <>
          <StormsDrawn waves={d.rows.get('wave_height_max_m')!} winds={d.rows.get('wind_speed_ms')} />
          <Attribution credits={d.attribution} />
        </>
      )}
    </Answer>
  );
}

function StormsDrawn({ waves, winds }: { waves: Row; winds: Row | undefined }) {
  const { t, lang, say } = useWords();
  const { ref, width } = useWidth();
  const { storms: list, doubtful } = useMemo(() => storms(waves, winds, 8), [waves, winds]);
  const top = Math.max(...list.map((s) => s.wave));
  return (
    <div ref={ref}>
      {list.length > 0 && (
        <p className={css.read}>{t('buoy.stormsWhole', { count: list.length, from: formatDay(waves.ts[0]!, lang), to: formatDay(waves.ts.at(-1)!, lang) })}</p>
      )}
      {width > 0 && list.length === 0 && <p className={css.note}>{t('buoy.noStorms')}</p>}
      <ol className={css.storms}>
        {list.map((s) => (
          <li key={s.ts}>
            <span>{formatDay(s.ts, lang)}</span>
            {/* a crest as high as the wave, all to one scale */}
            <svg viewBox="0 0 200 40" preserveAspectRatio="none" aria-hidden="true">
              <path d={`M0 40C60 40 ${70} ${40 - (s.wave / top) * 38} 112 ${40 - (s.wave / top) * 38}C134 ${40 - (s.wave / top) * 36} 128 ${40 - (s.wave / top) * 14} 146 ${40 - (s.wave / top) * 8}C160 38 176 40 200 40Z`} />
            </svg>
            <strong>{say(s.wave)} m</strong>
            <small>{t('buoy.stormWind', { v: formatShown(s.wind, 'm/s', lang) })}</small>
          </li>
        ))}
      </ol>
      {doubtful.length > 0 && (
        <p className={css.note}>{t('buoy.doubtful', { count: doubtful.length, v: say(doubtful[0]!.wave), day: formatDay(doubtful[0]!.ts, lang) })}</p>
      )}
    </div>
  );
}
