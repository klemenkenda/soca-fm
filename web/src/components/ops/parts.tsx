// Pieces of the operations pages: the tabs, a meter, a curve of the last day, a strip of runs.
import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { NavLink } from 'react-router';

import { formatTime, locale } from '../../format';
import { useNow } from '../../hooks';
import page from '../../pages/page.module.css';
import css from './ops.module.css';

export type Level = 'ok' | 'warning' | 'critical';

const TABS = [
  { to: '/ops', key: 'ops.tabs.status', end: true },
  { to: '/ops/machines', key: 'ops.tabs.machines' },
  { to: '/ops/live', key: 'ops.tabs.live' },
  { to: '/ops/history', key: 'ops.tabs.history' },
  { to: '/ops/missing', key: 'ops.tabs.missing' },
  { to: '/ops/processes', key: 'ops.tabs.processes' },
  { to: '/ops/jobs', key: 'ops.tabs.jobs' },
  { to: '/ops/loader', key: 'ops.tabs.loader' },
  { to: '/ops/data', key: 'ops.tabs.flow' },
];

/** A page that asks again by itself: when it last got an answer and how often it asks. */
export interface Refresh {
  /** ms since the epoch; 0 before the first answer */
  at: number;
  /** ms between two questions */
  every: number;
  fetching?: boolean;
}

export function OpsTabs({ refresh }: { refresh?: Refresh }) {
  const { t } = useTranslation();
  return (
    <nav className={css.tabs} aria-label={t('ops.title')}>
      {TABS.map((tab) => (
        <NavLink key={tab.to} to={tab.to} end={tab.end}>
          {t(tab.key)}
        </NavLink>
      ))}
      {refresh && <Refreshed {...refresh} />}
    </nav>
  );
}

/** "Updated 05:12:30, again in 25 s": the time of the last answer and the countdown to the next question. */
export function Refreshed({ at, every, fetching }: Refresh) {
  const { t, i18n } = useTranslation();
  const now = useNow(1000);
  if (!at) return null;
  const time = new Intl.DateTimeFormat(locale(i18n.language), { timeStyle: 'medium', timeZone: 'Europe/Ljubljana' }).format(at);
  const left = Math.max(0, Math.round((at + every - now) / 1000));
  const next = left >= 120 ? t('ops.refresh.minutes', { count: Math.round(left / 60) }) : t('ops.refresh.seconds', { count: left });
  return (
    <span className={css.refreshed} title={t('ops.refresh.every', { count: Math.round(every / 1000) })} aria-live="off">
      {fetching ? t('ops.refresh.now') : t('ops.refresh.at', { time, next })}
    </span>
  );
}

/** Warning and critical from a share in use; the word goes with the colour. */
export function levelOf(share: number | null | undefined, warn = 0.85, critical = 0.95): Level {
  if (share == null) return 'ok';
  return share >= critical ? 'critical' : share >= warn ? 'warning' : 'ok';
}

export function Meter({
  label,
  value,
  detail,
  share,
  level,
  tag,
  part,
}: {
  label: string;
  value: string;
  detail?: string;
  /** 0 to 1: how full the bar is. */
  share: number | null | undefined;
  level: Level;
  tag?: string;
  /** A part of the bar in a colour of its own, 0 to 1, and what it is. */
  part?: { share: number; text: string };
}) {
  const { t } = useTranslation();
  return (
    <div className={css.meter} data-level={level}>
      <span className={css.meterLabel}>
        {label}
        {tag && <span className={css.tag}>{tag}</span>}
        {level !== 'ok' && <span className={css.levelWord}>{t(`ops.levels.${level}`)}</span>}
      </span>
      <span className={css.meterValue}>
        {value}
        {detail && <small>{detail}</small>}
      </span>
      {/* a value that is no share of anything has no bar */}
      {share != null && (
        <div
          className={css.track}
          role="meter"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(share * 100)}
        >
          {part && <div className={css.part} style={{ width: `${Math.min(share, part.share) * 100}%` }} />}
          <div className={css.fill} style={{ width: `${Math.min(100, Math.max(0, (share - (part ? Math.min(share, part.share) : 0)) * 100))}%` }} />
        </div>
      )}
      {part && (
        <small className={css.partText}>
          <i aria-hidden="true" />
          {part.text}
        </small>
      )}
    </div>
  );
}

const W = 300;
const H = 44;

/** One value over the last day. Hover or touch shows the value of a moment. */
export function Curve({
  label,
  points,
  format,
  max,
}: {
  label: string;
  /** [seconds since 1970, value or null] */
  points: [number, number | null][];
  format: (value: number) => string;
  /** Fixed top of the scale (100 for a percentage); otherwise the largest value. */
  max?: number;
}) {
  const { t, i18n } = useTranslation();
  const box = useRef<SVGSVGElement>(null);
  const [at, setAt] = useState<number>();
  const known = points.filter((p): p is [number, number] => p[1] != null);
  const last = known.at(-1);
  if (known.length < 2) {
    return (
      <div className={css.curve}>
        <div className={css.curveHead}>
          <span>{label}</span>
          <b>{last ? format(last[1]) : t('state.noData')}</b>
        </div>
      </div>
    );
  }
  const t0 = points[0]![0];
  const t1 = points.at(-1)![0];
  const values = known.map((p) => p[1]);
  const top = max ?? Math.max(...values) * 1.1;
  const bottom = max != null ? 0 : Math.min(0, Math.min(...values));
  const x = (s: number) => ((s - t0) / Math.max(1, t1 - t0)) * W;
  const y = (v: number) => H - ((v - bottom) / Math.max(1e-9, top - bottom)) * H;
  let line = '';
  let pen = false;
  for (const [s, v] of points) {
    if (v == null) {
      pen = false;
      continue;
    }
    line += `${pen ? 'L' : 'M'}${x(s).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true;
  }
  const area = `M${x(known[0]![0]).toFixed(1)},${H}${known.map(([s, v]) => `L${x(s).toFixed(1)},${y(v).toFixed(1)}`).join('')}L${x(last![0]).toFixed(1)},${H}Z`;
  const shown = at == null ? undefined : known[at];

  const move = (event: PointerEvent<SVGSVGElement>) => {
    const rect = box.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return;
    const s = t0 + ((event.clientX - rect.left) / rect.width) * (t1 - t0);
    let best = 0;
    for (let i = 1; i < known.length; i++) if (Math.abs(known[i]![0] - s) < Math.abs(known[best]![0] - s)) best = i;
    setAt(best);
  };

  return (
    <div className={css.curve}>
      <div className={css.curveHead}>
        <span>{label}</span>
        <b>{format(last![1])}</b>
      </div>
      <svg
        ref={box}
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={t('ops.curveSummary', {
          label,
          min: format(Math.min(...values)),
          max: format(Math.max(...values)),
          now: format(last![1]),
        })}
        onPointerMove={move}
        onPointerDown={move}
        onPointerLeave={() => setAt(undefined)}
      >
        <path className={css.area} d={area} />
        <path className={css.line} d={line} vectorEffect="non-scaling-stroke" />
        {shown && (
          <line className={css.cross} x1={x(shown[0])} x2={x(shown[0])} y1={0} y2={H} vectorEffect="non-scaling-stroke" />
        )}
      </svg>
      {shown && (
        <div className={css.tip} style={{ left: `${(x(shown[0]) / W) * 100}%` }}>
          {format(shown[1])}
          <time dateTime={new Date(shown[0] * 1000).toISOString()}>{formatTime(shown[0] * 1000, i18n.language)}</time>
        </div>
      )}
    </div>
  );
}

/** A run as the supervisor's history keeps it: started, finished, exit code, errors, writes, rows. */
export type Run = [number, number, number | null, number, number, number];

export function runLevel(run: Run): Level {
  if (run[2] != null && run[2] !== 0) return 'critical';
  return run[3] > 0 ? 'warning' : 'ok';
}

export function RunStrip({ runs }: { runs: Run[] }) {
  const { t, i18n } = useTranslation();
  if (runs.length === 0) return null;
  return (
    <div className={css.runs} role="img" aria-label={t('ops.live.runsSummary', { count: runs.length, bad: runs.filter((r) => runLevel(r) !== 'ok').length })}>
      {runs.slice(-24).map((run) => (
        <i
          key={run[0]}
          data-level={runLevel(run)}
          title={t('ops.live.run', { time: formatTime(run[0] * 1000, i18n.language), rows: run[5], errors: run[3] })}
        />
      ))}
    </div>
  );
}

/** The end of a log, kept scrolled to its newest line as it grows (unless the reader has scrolled up). */
export function LogTail({ text }: { text: string }) {
  const box = useRef<HTMLPreElement>(null);
  const pinned = useRef(true);
  useEffect(() => {
    const el = box.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [text]);
  return (
    <pre
      ref={box}
      className={`${page.log} ${css.logTail}`}
      tabIndex={0}
      onScroll={(e) => {
        const el = e.currentTarget;
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
      }}
    >
      {text}
    </pre>
  );
}
