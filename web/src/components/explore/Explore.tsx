// A first look at one series, below the list it was chosen from: its curve with the warning lines,
// what its values were over the last year, how they spread, a typical day and a typical year, and
// how complete it is year by year.
import { useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../Link';
import { downloadUrl, useMe, useQuantities, useSeriesSample, useThresholds, type Series } from '../../api/queries';
import { formatDay, formatNumber, formatShown, formatUnit, formatValue, plainCode, shownUnit, shownValue, shownValues } from '../../format';
import { Download } from '../Download';
import { toneOf } from '../../colours';
import { listed } from '../remarks';
import { SeriesChart } from '../SeriesChart';
import { Loading } from '../states';
import css from './explore.module.css';
import { completeness, histogram, profile, summarise, type Bin, type Profile } from './stats';
import { placeName } from '../../placeName';

const ZONE = 'Europe/Ljubljana';

/** Fraction digits for about three significant ones: 41.1, 2.17, 128. */
export const digits = (v: number) =>
  v === 0 || !Number.isFinite(v) ? 0 : Math.max(0, Math.min(4, 2 - Math.floor(Math.log10(Math.abs(v)))));
const YEAR_MS = 365.25 * 86400_000;

export function Explore({ series, onClose }: { series: Series; onClose?: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  const me = useMe();
  const code = series.quantity ?? series.variable ?? '';
  const { name } = listed(t, lang, series, quantities.data?.get(code)?.name, plainCode(code));
  // all below is in the unit that is shown
  const own = shownUnit(series.unit);
  const unit = formatUnit(own);

  const [opened] = useState(() => Date.now()); // a series without values ends where it is looked at
  const last = series.last_ts ? Date.parse(series.last_ts) : opened;
  const first = series.first_ts ? Date.parse(series.first_ts) : last - YEAR_MS;
  const end = new Date(last + 1000).toISOString();
  const yearStart = new Date(Math.max(first, last - YEAR_MS)).toISOString();
  const long = last - first > 1.2 * YEAR_MS;
  // the last year as finely as fits; the whole history by day, for the year's shape and the gaps
  const recent = useSeriesSample(series.series_id, yearStart, end, 20_000);
  const all = useSeriesSample(series.series_id, new Date(first).toISOString(), end, 8_000, long);
  const history = long ? all : recent;
  const recentValues = useMemo(() => shownValues(recent.data?.value, series.unit) ?? [], [recent.data, series.unit]);
  const historyValues = useMemo(() => shownValues(history.data?.value, series.unit) ?? [], [history.data, series.unit]);
  const rules = useThresholds(series.series_id, lang);

  const summary = useMemo(() => (recent.data ? summarise(recent.data.ts, recentValues) : null), [recent.data, recentValues]);
  const bins = useMemo(() => histogram(recentValues), [recentValues]);
  const subDaily =
    recent.data != null &&
    recent.data.resolution !== '1d' &&
    (series.period_s ?? 0) < 86400 &&
    series.time_label !== 'local_day';
  const day = useMemo(
    () => (subDaily && recent.data ? profile(recent.data.ts, recentValues, 'hour', ZONE) : []),
    [subDaily, recent.data, recentValues],
  );
  const year = useMemo(
    () =>
      history.data
        ? profile(history.data.ts, historyValues, 'month', series.time_label === 'local_day' ? 'UTC' : ZONE)
        : [],
    [history.data, historyValues, series.time_label],
  );
  const years = useMemo(
    () =>
      history.data && (history.data.resolution === '1d' || (series.period_s ?? 0) >= 86400)
        ? completeness(history.data.ts, history.data.value)
        : [],
    [history.data, series.period_s],
  );
  const bare = (v: number) => formatShown(v, own, lang, digits(v));
  const number = (v: number) => formatValue(v, own, lang, digits(v));
  const lines = (rules.data?.items ?? []).map((r) => ({ value: shownValue(r.value, series.unit), level: r.level }));

  return (
    <section className={css.explore} style={toneOf(series.quantity)} aria-labelledby="explore-title">
      <header className={css.head}>
        <div>
          <h2 id="explore-title">{series.place ? t('explore.at', { name, place: placeName(series.place, t) }) : name}</h2>
          <p className={css.key}>{series.key}</p>
        </div>
        <div className={css.links}>
          <Link to={`/series/${series.series_id}`}>{t('explore.page')}</Link>
          {series.entity_id != null && series.on_map !== false && <Link to={`/map?place=${series.entity_id}`}>{t('explore.onMap')}</Link>}
          {me.data?.may_download && (
            <Download href={downloadUrl({ series: [series.series_id] })} sources={[series.source]}>
              {t('catalogue.download')}
            </Download>
          )}
          {onClose && (
            <button type="button" className={css.close} onClick={onClose} aria-label={t('explore.close')}>
              ×
            </button>
          )}
        </div>
      </header>

      <SeriesChart series={series} label={name} />

      <h3 className={css.subhead}>{t('explore.yearTitle')}</h3>
      {recent.isPending ? (
        <Loading />
      ) : recent.data?.remarks ? (
        <p className={css.quiet}>{t('explore.limits')}</p>
      ) : !summary ? (
        <p className={css.quiet}>{t('state.noData')}</p>
      ) : (
        <>
          <dl className={css.numbers}>
            <Num label={t('explore.n')}>
              {formatNumber(summary.n, lang)}
              {summary.missing > 0 && (
                <small>
                  {t('explore.missing', {
                    share: formatNumber((100 * summary.missing) / (summary.n + summary.missing), lang, 1),
                  })}
                </small>
              )}
            </Num>
            <Num label={t('explore.mean')}>
              {number(summary.mean)}
              <small>{t('explore.sd', { value: bare(summary.sd) })}</small>
            </Num>
            <Num label={t('explore.median')}>{number(summary.q.p50)}</Num>
            <Num label={t('explore.middle')}>
              {bare(summary.q.p5)} – {number(summary.q.p95)}
            </Num>
            <Num label={t('explore.min')}>
              {number(summary.min)}
              <small>{formatDay(summary.minAt, lang)}</small>
            </Num>
            <Num label={t('explore.max')}>
              {number(summary.max)}
              <small>{formatDay(summary.maxAt, lang)}</small>
            </Num>
          </dl>
          <p className={css.note}>
            {t('explore.from', {
              from: formatDay(recent.data!.ts[0]!, lang),
              to: formatDay(recent.data!.ts.at(-1)!, lang),
            })}{' '}
            {recent.data!.resolution !== 'raw' && t(`chart.resolution.${recent.data!.resolution}`)}
          </p>

          <div className={css.grid}>
            <Card title={t('explore.spread')} hint={t('explore.spreadHint')}>
              <Histogram bins={bins} lines={lines} lang={lang} unit={unit} />
            </Card>
            {day.length >= 12 && day.every((h) => h.n >= 7) ? (
              <Card title={t('explore.day')} hint={t('explore.dayHint')}>
                <ProfileChart
                  rows={day}
                  keys={24}
                  label={(k) => `${k}`}
                  lang={lang}
                  unit={unit}
                  name={t('explore.hour')}
                />
              </Card>
            ) : null}
            {year.length >= 6 && (
              <Card title={t('explore.typicalYear')} hint={t(long ? 'explore.yearHintAll' : 'explore.yearHint')}>
                <ProfileChart
                  rows={year}
                  keys={12}
                  first={1}
                  label={(k) =>
                    new Intl.DateTimeFormat(lang, { month: 'short', timeZone: 'UTC' }).format(Date.UTC(2001, k - 1, 15))
                  }
                  lang={lang}
                  unit={unit}
                  name={t('explore.month')}
                />
              </Card>
            )}
            {years.length >= 2 && (
              <Card title={t('explore.complete')} hint={t('explore.completeHint')}>
                <Years rows={years} lang={lang} />
              </Card>
            )}
          </div>
        </>
      )}
    </section>
  );
}

function Num({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={css.num}>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Card({ title, hint, children }: { title: string; hint: string; children: ReactNode }) {
  return (
    <figure className={css.card}>
      <figcaption>
        <b>{title}</b>
        <span>{hint}</span>
      </figcaption>
      {children}
    </figure>
  );
}

const W = 480;
const H = 180;
const PAD = { l: 44, r: 10, t: 10, b: 24 };
const LINE_INK: Record<string, string> = { info: 'var(--muted)', warning: 'var(--cat-2)', alarm: 'var(--rose)' };

function ticks(lo: number, hi: number, n = 4): number[] {
  const raw = (hi - lo) / n || 1;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw)!;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v / step) * step || 0);
  return out;
}

function Histogram({
  bins,
  lines,
  lang,
  unit,
}: {
  bins: Bin[];
  lines: { value: number; level: string }[];
  lang: string;
  unit: string;
}) {
  const { t } = useTranslation();
  if (bins.length === 0) return null;
  const lo = bins[0]!.from;
  const hi = bins.at(-1)!.to;
  const top = Math.max(...bins.map((b) => b.n));
  const total = bins.reduce((a, b) => a + b.n, 0);
  const x = (v: number) => PAD.l + ((v - lo) / (hi - lo || 1)) * (W - PAD.l - PAD.r);
  const y = (n: number) => H - PAD.b - (n / top) * (H - PAD.t - PAD.b);
  const shown = lines.filter((l) => l.value >= lo && l.value <= hi);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={css.svg} role="img" aria-label={t('explore.spread')}>
      <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} className={css.axis} />
      {bins.map((b) => (
        <rect
          key={b.from}
          className={css.bar}
          x={x(b.from) + 1}
          width={Math.max(1, x(b.to) - x(b.from) - 2)}
          y={y(b.n)}
          height={H - PAD.b - y(b.n)}
          rx={2}
        >
          <title>
            {`${formatNumber(b.from, lang, 3)} – ${formatNumber(b.to, lang, 3)} ${unit}: ${formatNumber(b.n, lang)} (${formatNumber((100 * b.n) / total, lang, 1)} %)`}
          </title>
        </rect>
      ))}
      {shown.map((l) => (
        <line
          key={`${l.level}${l.value}`}
          x1={x(l.value)}
          x2={x(l.value)}
          y1={PAD.t}
          y2={H - PAD.b}
          stroke={LINE_INK[l.level]}
          strokeWidth={1.5}
          strokeDasharray={l.level === 'alarm' ? undefined : '5 3'}
        >
          <title>{`${t(`chart.level.${l.level}`)} ${formatShown(l.value, unit, lang, 3)} ${unit}`}</title>
        </line>
      ))}
      {ticks(lo, hi).map((v) => (
        <text key={v} x={x(v)} y={H - 6} className={css.tick} textAnchor="middle">
          {formatNumber(v, lang, 3)}
        </text>
      ))}
    </svg>
  );
}

function ProfileChart({
  rows,
  keys,
  first = 0,
  label,
  lang,
  unit,
  name,
}: {
  rows: Profile[];
  keys: number;
  first?: number;
  label: (k: number) => string;
  lang: string;
  unit: string;
  name: string;
}) {
  const say = (v: number) => formatShown(v, unit, lang, 3);
  const lo = Math.min(...rows.map((r) => r.p10));
  const hi = Math.max(...rows.map((r) => r.p90));
  const pad = (hi - lo) * 0.08 || 1;
  const [a, b] = [lo - pad, hi + pad];
  const x = (k: number) => PAD.l + ((k - first + 0.5) / keys) * (W - PAD.l - PAD.r);
  const y = (v: number) => H - PAD.b - ((v - a) / (b - a)) * (H - PAD.t - PAD.b);
  const band =
    rows.map((r, i) => `${i ? 'L' : 'M'}${x(r.key)},${y(r.p90)}`).join('') +
    [...rows]
      .reverse()
      .map((r) => `L${x(r.key)},${y(r.p10)}`)
      .join('') +
    'Z';
  const mean = rows.map((r, i) => `${i ? 'L' : 'M'}${x(r.key)},${y(r.mean)}`).join('');
  const every = keys > 12 ? 3 : 1;
  return (
    <>
      <svg viewBox={`0 0 ${W} ${H}`} className={css.svg} role="img" aria-label={name}>
        {ticks(a, b).map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className={css.rule} />
            <text x={PAD.l - 6} y={y(v) + 4} className={css.tick} textAnchor="end">
              {formatNumber(v, lang, 3)}
            </text>
          </g>
        ))}
        <path d={band} className={css.band} />
        <path d={mean} className={css.mean} />
        {rows.map((r) => (
          <circle key={r.key} cx={x(r.key)} cy={y(r.mean)} r={9} className={css.hit}>
            <title>{`${name} ${label(r.key)}: ${say(r.mean)} ${unit} (${say(r.p10)} – ${say(r.p90)})`}</title>
          </circle>
        ))}
        {rows
          .filter((r) => (r.key - first) % every === 0)
          .map((r) => (
            <text key={r.key} x={x(r.key)} y={H - 6} className={css.tick} textAnchor="middle">
              {label(r.key)}
            </text>
          ))}
      </svg>
      <details className={css.table}>
        <summary>{name}</summary>
        <table>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <th>{label(r.key)}</th>
                <td>{say(r.mean)}</td>
                <td>
                  {say(r.p10)} – {say(r.p90)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </>
  );
}

function Years({ rows, lang }: { rows: { year: number; share: number; days: number }[]; lang: string }) {
  const { t } = useTranslation();
  const n = rows.length;
  const x = (i: number) => PAD.l + (i / n) * (W - PAD.l - PAD.r);
  const y = (s: number) => H - PAD.b - s * (H - PAD.t - PAD.b);
  const every = Math.ceil(n / 8);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={css.svg} role="img" aria-label={t('explore.complete')}>
      {[0, 0.5, 1].map((s) => (
        <g key={s}>
          <line x1={PAD.l} x2={W - PAD.r} y1={y(s)} y2={y(s)} className={css.rule} />
          <text x={PAD.l - 6} y={y(s) + 4} className={css.tick} textAnchor="end">
            {`${s * 100} %`}
          </text>
        </g>
      ))}
      {rows.map((r, i) => (
        <rect
          key={r.year}
          className={css.bar}
          x={x(i) + 1}
          width={Math.max(1, (W - PAD.l - PAD.r) / n - 2)}
          y={y(Math.min(1, r.share))}
          height={H - PAD.b - y(Math.min(1, r.share))}
          rx={2}
        >
          <title>
            {t('explore.yearDays', {
              year: r.year,
              days: formatNumber(r.days, lang),
              share: formatNumber(100 * r.share, lang, 0),
            })}
          </title>
        </rect>
      ))}
      {rows
        .filter((_, i) => i % every === 0)
        .map((r) => (
          <text
            key={r.year}
            x={x(rows.indexOf(r)) + (W - PAD.l - PAD.r) / n / 2}
            y={H - 6}
            className={css.tick}
            textAnchor="middle"
          >
            {r.year}
          </text>
        ))}
    </svg>
  );
}
