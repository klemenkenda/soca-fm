// What came of what was due, a cell per day, week, month or year. One stop for the keyboard: the arrows go through
// the cells and each is told in words; Enter or a click goes one step nearer.
import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';

import type { MissingUnit } from '../../api/queries';
import { formatNumber, locale } from '../../format';
import css from './missing.module.css';

/** What a cell is; hours have an answer of their own. */
export type CellUnit = MissingUnit | 'hour';

export interface Cell {
  start: string; came: number; due: number; missing: number; whole?: number;
  why?: { code: string; n?: number | null; of?: number | null } | null;
  silent?: number; untold?: number; doubtful?: number; hidden?: number; fewer?: boolean;
}
export type Level = 'ok' | 'p1' | 'p2' | 'p3' | 'p4' | 'none' | 'wait' | 'off';
export const LEVELS = ['ok', 'p1', 'p2', 'p3', 'p4', 'none', 'wait'] as const;

/** Under 2 % missing is complete, as in the counting. `off`: there is nothing to say of this time. */
export function levelOf(cell: Cell | undefined): Level {
  if (!cell) return 'off';
  if (cell.due <= 0) return 'wait';
  const share = cell.missing / cell.due;
  if (share >= 1) return 'none';
  return share <= 0.02 ? 'ok' : share < 0.1 ? 'p1' : share < 0.3 ? 'p2' : share < 0.6 ? 'p3' : 'p4';
}

/** "23 December, 14:00 – 15:00", in local time. */
function hourName(start: string, lang: string): string {
  const say = (at: number, o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(locale(lang), { ...o, timeZone: 'Europe/Ljubljana' }).format(at);
  const from = Date.parse(start);
  const time = { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' } as const;
  return `${say(from, { day: 'numeric', month: 'long' })}, ${say(from, time)} – ${say(from + 3_600_000, time)}`;
}

/** "17 December 2026", "week from 14 December 2026", "December 2026", "2026". A date has no zone of its own. */
export function cellName(start: string, unit: CellUnit, lang: string): string {
  if (unit === 'hour') return hourName(start, lang);
  const say = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(locale(lang), { ...o, timeZone: 'UTC' }).format(new Date(start));
  if (unit === 'year') return start.slice(0, 4);
  if (unit === 'month') return say({ month: 'long', year: 'numeric' });
  const day = say({ dateStyle: 'long' });
  return unit === 'week' ? `${day} + 6` : day;
}

export function shareText(missing: number, due: number, lang: string, under1: string): string {
  const share = (100 * missing) / due;
  return share < 1 ? under1 : `${formatNumber(share, lang, 0)} %`;
}

export function MissingStrip({ starts, cells, unit, label, single, absent, onNearer }: {
  starts: string[]; cells: Cell[]; unit: CellUnit; label: string;
  /** one place: a whole day without anything gets its mark; of a large source only what every place lacks */
  single?: boolean;
  /** what a cell without counts means; without it: nothing known */
  absent?: (start: string) => Level;
  onNearer?: (start: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const box = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<number>();
  const by = new Map(cells.map((c) => [c.start, c]));
  const n = (value: number) => formatNumber(value, lang, 0);

  const told = (start: string): string[] => {
    const cell = by.get(start);
    const level = levelOf(cell);
    if (!cell) {
      const other = absent?.(start) ?? 'off';
      return [t(other === 'ok' ? 'opsMissing.noGap' : other === 'wait' ? 'opsMissing.wait' : 'opsMissing.noCell')];
    }
    return [
      level === 'wait' ? t('opsMissing.wait')
        : level === 'ok' ? t('opsMissing.cameAll', { came: n(cell.came) })
          : t('opsMissing.came', { came: n(cell.due - cell.missing), due: n(cell.due) }),
      cell.silent ? t('opsMissing.silent', { count: cell.silent }) : '',
      cell.fewer ? t('opsMissing.fewer') : '',
      cell.doubtful ? t('opsMissing.doubtful', { n: n(cell.doubtful) }) : '',
      cell.hidden ? t('opsMissing.hidden', { n: n(cell.hidden) }) : '',
    ].filter(Boolean);
  };
  /** Why, as a sentence of its own. */
  const reason = (start: string): string => {
    const cell = by.get(start);
    const level = levelOf(cell);
    return cell?.why && level !== 'ok' && (level !== 'wait' || cell.why.code === 'not_asked') ? t(`opsMissing.why.${cell.why.code}`, { n: cell.why.n, of: cell.why.of }) : '';
  };
  const clamp = (i: number) => Math.max(0, Math.min(starts.length - 1, i));
  const move = (event: PointerEvent) => {
    const rect = box.current?.getBoundingClientRect();
    if (rect?.width) setAt(clamp(Math.floor(((event.clientX - rect.left) / rect.width) * starts.length)));
  };
  const key = (event: KeyboardEvent) => {
    const now = at ?? starts.length - 1;
    if (event.key === 'Escape') return setAt(undefined);
    if (event.key === 'Enter' && onNearer) return onNearer(starts[now]!);
    const to = { ArrowRight: now + 1, ArrowUp: now + 1, ArrowLeft: now - 1, ArrowDown: now - 1, Home: 0, End: starts.length - 1 }[event.key];
    if (to == null) return;
    event.preventDefault();
    setAt(clamp(to));
  };
  const lit = starts[at ?? starts.length - 1]!;
  const place = at == null ? 0 : (at + 0.5) / starts.length;
  return (
    <div className={css.strip}>
      <div
        ref={box}
        className={css.cells}
        data-many={starts.length > 60 || undefined}
        role="slider"
        tabIndex={0}
        aria-label={t('opsMissing.stripOf', { name: label })}
        aria-valuemin={0}
        aria-valuemax={starts.length - 1}
        aria-valuenow={at ?? starts.length - 1}
        aria-valuetext={`${cellName(lit, unit, lang)}: ${told(lit).join(', ')}${reason(lit) && `. ${reason(lit)}`}`}
        onPointerMove={move}
        onPointerDown={move}
        onPointerLeave={() => setAt(undefined)}
        onFocus={() => setAt((i) => i ?? starts.length - 1)}
        onBlur={() => setAt(undefined)}
        onKeyDown={key}
        onClick={() => at != null && onNearer?.(starts[at]!)}
      >
        {starts.map((start, i) => {
          const cell = by.get(start);
          const level = cell ? levelOf(cell) : (absent?.(start) ?? 'off');
          const whole = cell && level !== 'none' && (single ? (cell.whole ?? 0) > 0 : (cell.whole ?? 0) > 0 || (cell.silent ?? 0) > 0);
          return <i key={start} data-m={level} data-whole={whole || undefined} data-fewer={cell?.fewer || undefined} data-lit={i === at || undefined} />;
        })}
      </div>
      {at != null && (
        <div className={css.tip} aria-hidden="true" style={place > 0.5 ? { right: `${(1 - place) * 100}%` } : { left: `${place * 100}%` }}>
          <b>{cellName(lit, unit, lang)}</b>
          {[...told(lit), reason(lit)].filter(Boolean).map((line) => <span key={line}>{line}</span>)}
        </div>
      )}
    </div>
  );
}
