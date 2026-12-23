// The sources one after another on a line of time: to zoom, to drag, to filter and to play.
import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react';

import { colourOf } from '../../components/catalogue/fields';
import { useWidth } from '../buoy/parts';
import board from '../dashboard.module.css';
import { useStill } from '../through/still';
import css from './arrivals.module.css';
import { Card } from './Card';
import { choose, fits, show, toggled, useCame, useChosen, type Came, type Uses } from './data';
import { busiest, DAY, HOUR, instant, LONG, pace, pieces, piles, PITCH, STEPS, steps, unitFor, wall, within, type Piece, type Unit } from './scale';
import { useWords } from './words';

const ROWS = 8;
/** The fields whose colour is too light for a white sign. */
const DARK = new Set(['weather', 'air', 'energy', 'society', 'other']);
const TICKS: Unit[] = ['10min', 'hour', '3h', '6h', '12h', 'day', 'week', 'month', 'quarter', 'year'];
/** How long Play takes for all of them, and the least a source stands alone. */
const PLAY_MS = 14_000;

export function Timeline({ items, now }: { items: Parameters<typeof useCame>[0]; now: number }) {
  const { t, num, momentIn, full, day, field, tick, piece } = useWords();
  const { ref, width } = useWidth();
  const still = useStill();
  const chosen = useChosen();
  const asked = chosen.part;
  const { came, families } = useCame(items);
  const first = came[0]?.at ?? now - DAY;
  const span = now - first;
  const moment = momentIn(first, now);
  const whole = useMemo<Piece>(() => ({ from: first - Math.max(HOUR, 0.02 * span), to: now + Math.max(HOUR, 0.02 * span) }), [first, now, span]);
  const [shown, setShown] = useState<number | null>(null); // Play: how many have come; null: all
  const [hover, setHover] = useState<string | null>(null);
  const drag = useRef<{ x: number; view: Piece; moved: boolean } | null>(null);
  const view = asked ? within(asked.from, asked.to, whole) : whole;
  const long = view.to - view.from;

  const seen = came.filter((s) => fits(s, chosen));
  const { fresh, unit: beat } = pace(span);
  const { unit, piles: stacks } = useMemo(() => piles(seen, view.from, view.to, width, ROWS), [seen, view.from, view.to, width]);
  const arrived = shown === null ? seen.length : Math.min(shown, seen.length);
  const last = arrived > 0 ? seen[arrived - 1] : undefined;
  const top = busiest(seen.map((s) => s.at), beat); // prettier-ignore

  useEffect(() => {
    if (shown === null) return;
    const end = setTimeout(() => setShown(shown >= seen.length ? null : shown + 1), shown >= seen.length ? 900 : Math.min(600, PLAY_MS / seen.length));
    return () => clearTimeout(end);
  }, [shown, seen.length]);

  const at = seen.find((s) => s.name === chosen.source)?.at;

  if (!came.length) return <p>{t('arrivals.none')}</p>;
  const zoom = (wanted: number, around?: number) => {
    // around what is chosen when it is in the picture, else around the middle; from the whole, around the newest
    const middle = around ?? (at !== undefined && at >= view.from && at < view.to ? at : asked ? (view.from + view.to) / 2 : (seen.at(-1)?.at ?? now));
    show(wanted >= whole.to - whole.from ? null : { from: middle - wanted / 2, to: middle + wanted / 2 });
  };
  const pan = (by: number) => show(within(view.from + by * long, view.to + by * long, whole));
  const x = (time: number) => ((time - view.from) / long) * width;
  const keys = (e: KeyboardEvent) => {
    const act = { '+': () => zoom(long / 2), '=': () => zoom(long / 2), '-': () => zoom(long * 2), PageUp: () => pan(-0.8), PageDown: () => pan(0.8), Escape: () => show(null) }[e.key];
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (act) act();
    else if (step) {
      const visible = seen.filter((s) => s.at >= view.from && s.at < view.to);
      const i = visible.findIndex((s) => s.name === chosen.source);
      const next = visible[i < 0 ? (step > 0 ? 0 : visible.length - 1) : i + step];
      if (next) choose({ source: next.name });
    } else return;
    e.preventDefault();
  };
  const move = (e: PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const by = e.clientX - d.x;
    if (!d.moved && Math.abs(by) < 6) return;
    if (!d.moved) e.currentTarget.setPointerCapture(e.pointerId);
    d.moved = true;
    const shift = (-by / width) * (d.view.to - d.view.from);
    show(within(d.view.from + shift, d.view.to + shift, whole));
  };

  const tight = (LONG.day / long) * width < 74 && (LONG.day / long) * width >= 40; // days fit without their names
  const tickUnit = tight ? 'day' : unitFor(long, width, 74, TICKS);
  // a word stands only where the next line leaves room for it
  const ticks = pieces(view.from, view.to, tickUnit).map((p) => {
    const [text, start] = [tick(p.from, tickUnit, tight), Math.max(2, x(p.from) + 5)];
    return { at: x(p.from), start, text: Math.min(x(p.to), width) - start >= 6.4 * text.length - 6 ? text : '' };
  });
  const nights = (LONG.day / long) * width >= 60 ? pieces(view.from - DAY, view.to, 'day').map((d) => ({ from: instant(wall(d.from) + 20 * HOUR), to: instant(wall(d.from) + 30 * HOUR) })) : [];
  const height = Math.max(4, ...stacks.map((p) => (p.joined ? 3 : Math.min(ROWS, p.items.length)))) * PITCH + 14;
  const order = new Map(seen.map((s, i) => [s.name, i]));
  const spoken = seen.find((s) => s.name === hover) ?? (shown !== null ? last : (seen.find((s) => s.name === chosen.source) ?? last));
  const mark = (s: Came, left: number, bottom: number) => (
    <button
      key={s.name}
      type="button"
      tabIndex={-1}
      className={css.mark}
      style={{ '--c': colourOf(s.family), left, bottom } as CSSProperties}
      data-hidden={order.get(s.name)! >= arrived || undefined}
      data-dark={DARK.has(s.family) || undefined}
      data-new={s.at > now - fresh || undefined}
      aria-pressed={s.name === chosen.source}
      aria-label={`${s.title}, ${moment(s.at)}`}
      title={`${s.title}, ${moment(s.at)}`}
      onMouseEnter={() => setHover(s.name)}
      onMouseLeave={() => setHover(null)}
      onClick={() => !drag.current?.moved && choose({ source: s.name })}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true">
        {!!s.forecasts?.length && <path d={s.dashboards?.length ? 'M5 11l4-4 4 3 6-5' : 'M5 15l4-5 4 3 6-6'} />}
        {!!s.dashboards?.length && <path d={s.forecasts?.length ? 'M6 15h4v4H6zM14 15h4v4h-4z' : 'M6 7h5v10H6zM14 7h4v4h-4zM14 14h4v3h-4z'} />}
      </svg>
    </button>
  );

  return (
    <div className={css.timeline}>
      <dl className={css.numbers}>
        <div>
          <dt>{t('arrivals.all')}</dt>
          <dd data-testid="count">{num(arrived)}</dd>
        </div>
        <div>
          <dt>{t(`arrivals.new.${beat}`)}</dt>
          <dd>{num(seen.filter((s) => s.at > now - fresh).length)}</dd>
        </div>
        {top && (
          <div>
            <dt>{t(`arrivals.busiest.${beat}`)}</dt>
            <dd>
              {num(top.n)}{' '}
              <button type="button" className={css.link} onClick={() => show({ from: top.from, to: top.to })}>
                {piece(top.from, beat)}
              </button>
            </dd>
          </div>
        )}
      </dl>

      <div className={css.filters} role="group" aria-label={t('arrivals.filter')}>
        {families.map(([f, n]) => (
          <button key={f} type="button" aria-pressed={chosen.families.includes(f)} style={{ '--c': colourOf(f) } as CSSProperties} onClick={() => choose({ families: toggled(chosen.families, f) })}>
            <i />
            {field(f)} <span>{n}</span>
          </button>
        ))}
        {(['forecasts', 'dashboards'] as Uses[]).map((u) => (
          <button key={u} type="button" aria-pressed={chosen.uses.includes(u)} onClick={() => choose({ uses: toggled(chosen.uses, u) })}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d={u === 'forecasts' ? 'M4 16l5-6 4 3 7-7' : 'M5 6h6v12H5zM14 6h5v5h-5zM14 14h5v4h-5z'} />
            </svg>
            {t(`arrivals.with.${u}`)}
          </button>
        ))}
        {(chosen.families.length > 0 || chosen.uses.length > 0) && (
          <button type="button" className={css.link} onClick={() => choose({ families: [], uses: [] })}>
            {t('arrivals.clear')}
          </button>
        )}
      </div>

      <div
        ref={ref}
        className={css.track}
        data-playing={(shown !== null && !still) || undefined}
        style={{ height: height + 48 }}
        tabIndex={0}
        role="group"
        aria-label={t('arrivals.line', { from: full(view.from), to: full(view.to), n: num(seen.filter((s) => s.at >= view.from && s.at < view.to).length) })}
        onKeyDown={keys}
        onPointerDown={(e) => {
          if (e.button === 0) drag.current = { x: e.clientX, view, moved: false };
        }}
        onPointerMove={move}
        onPointerUp={() => setTimeout(() => (drag.current = null))}
        onPointerCancel={() => (drag.current = null)}
      >
        {width > 0 && (
          <>
            <svg className={css.ground} width={width} height={height + 48} aria-hidden="true">
              {nights.map((n) => (
                <rect key={n.from} className={css.night} x={x(n.from)} y="0" width={x(n.to) - x(n.from)} height={height} />
              ))}
              {ticks.map((p) => (
                <g key={p.at}>
                  <line className={css.grid} x1={p.at} x2={p.at} y1="0" y2={height + 8} />
                  <text x={p.start} y={height + 30}>
                    {p.text}
                  </text>
                </g>
              ))}
              <line className={css.axis} x1="0" x2={width} y1={height} y2={height} />
              {now >= view.from && now < view.to && <line className={css.now} x1={x(now)} x2={x(now)} y1="0" y2={height} />}
              {seen.slice(0, arrived).map((s) => s.at >= view.from && s.at < view.to && <line key={s.name} stroke={colourOf(s.family)} strokeWidth="2" x1={x(s.at)} x2={x(s.at)} y1={height + 1} y2={height + (s.name === spoken?.name ? 16 : 9)} />)}
            </svg>
            {stacks.flatMap((p) => {
              if (p.joined) {
                const here = p.items.filter((s) => order.get(s.name)! < arrived).length;
                return [
                  <button
                    key={p.from}
                    type="button"
                    className={css.joined}
                    data-hidden={here === 0 || undefined}
                    style={{ left: Math.min(Math.max(24, p.x + p.wide / 2), width - 24), bottom: 48 + 1.5 * PITCH }}
                    aria-label={t('arrivals.joined', { count: p.items.length, n: num(p.items.length), when: day(p.from) })}
                    onClick={() => {
                      if (drag.current?.moved) return;
                      const [a, b] = [p.items[0]!.at, p.items.at(-1)!.at];
                      show({ from: a - 0.08 * (b - a) - 5 * 60_000, to: b + 0.08 * (b - a) + 5 * 60_000 });
                    }}
                  >
                    {num(here)}
                  </button>,
                ];
              }
              const columns = Math.max(1, Math.ceil(p.items.length / ROWS));
              const left = p.x + (p.wide - columns * PITCH) / 2;
              return p.items.map((s, i) => mark(s, left + Math.floor(i / ROWS) * PITCH + 1, 48 + 5 + (i % ROWS) * PITCH));
            })}
            {!seen.length && <p className={css.empty}>{t('arrivals.nothing')}</p>}
          </>
        )}
      </div>

      <div className={css.controls}>
        <button
          type="button"
          className={css.play}
          disabled={!seen.length}
          onClick={() => {
            if (shown === null) show(null);
            setShown(shown === null ? 0 : null);
          }}
        >
          {t(shown === null ? 'arrivals.play' : 'arrivals.stop')}
        </button>
        <div className={board.segment} role="group" aria-label={t('arrivals.zoom')}>
          <button type="button" aria-pressed={!asked} onClick={() => show(null)}>
            {t('arrivals.whole')}
          </button>
          {steps(span).map((s) => (
            <button key={s} type="button" aria-pressed={!!asked && Math.abs(long - STEPS[s]) < MIN_DIFFERENCE} onClick={() => zoom(STEPS[s])}>
              {t(`arrivals.step.${s}`)}
            </button>
          ))}
        </div>
        <div className={board.segment} role="group" aria-label={t('arrivals.move')}>
          <button type="button" disabled={view.from <= whole.from} aria-label={t('arrivals.earlier')} onClick={() => pan(-0.6)}>
            ‹
          </button>
          <button type="button" disabled={view.to >= whole.to} aria-label={t('arrivals.later')} onClick={() => pan(0.6)}>
            ›
          </button>
          <button type="button" disabled={!asked} aria-label={t('arrivals.out')} onClick={() => zoom(long * 2)}>
            −
          </button>
          <button type="button" aria-label={t('arrivals.in')} onClick={() => zoom(long / 2)}>
            +
          </button>
        </div>
        {asked && <span className={css.small}>{`${moment(view.from)} – ${moment(view.to)}`}</span>}
      </div>
      {spoken && <Card source={spoken} now={now} />}
      <p className={css.small}>
        {t('arrivals.meaning')} {!asked && t(`arrivals.pile.${unit}`)}
      </p>
    </div>
  );
}
const MIN_DIFFERENCE = HOUR / 2;
