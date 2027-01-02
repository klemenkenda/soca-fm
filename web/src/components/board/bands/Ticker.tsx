// A band of text that runs by itself when it is longer than its place. It stops under the pointer and while something in
// it has the focus; whoever wants no motion sees it stand and change item by item. Only `transform` moves, which costs a
// screen that is on for weeks next to nothing.
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type FocusEvent, type ReactNode } from 'react';

import css from './bands.module.css';
import { samePlace } from './order';

/** How far it runs in a second, in the size of its letters: slow enough to read from afar. */
const SPEED = 3.6;
/** How long an item stands where nothing moves. */
const STAND_MS = 7_000;

const STILL = '(prefers-reduced-motion: reduce)';
const useStill = () =>
  useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia?.(STILL);
      query?.addEventListener('change', changed);
      return () => query?.removeEventListener('change', changed);
    },
    () => window.matchMedia?.(STILL)?.matches ?? false,
  );

export interface Running {
  key: string;
  /** `copy`: drawn a second time behind the first, for the eye only. */
  show: (copy: boolean) => ReactNode;
}

/** `short`: what is written where there is no room for the whole label. */
export function Ticker({ label, short = label, speed = SPEED, items, none }: { label: string; short?: string; speed?: number; items: Running[]; none: string }) {
  const still = useStill();
  const view = useRef<HTMLDivElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const [width, setWidth] = useState({ list: 0, view: 0 });
  const runs = width.list > width.view;

  /** Where each item begins, as last drawn. */
  const lefts = useRef(new Map<string, number>());
  const moving = useRef<Animation | null>(null);
  const stands = useRef(0);
  const held = useRef({ pointer: false, focus: false });

  const empty = items.length === 0;
  useEffect(() => {
    if (!view.current || !list.current || typeof ResizeObserver === 'undefined') return;
    const [v, l] = [view.current, list.current];
    const seen = new ResizeObserver(() => setWidth((w) => (w.list === l.offsetWidth && w.view === v.clientWidth ? w : { list: l.offsetWidth, view: v.clientWidth })));
    seen.observe(v);
    seen.observe(l);
    return () => seen.disconnect();
  }, [empty]);

  /** How far the band has run. */
  const where = useCallback(() => {
    const { currentTime, effect } = moving.current ?? {};
    const round = Number(effect?.getComputedTiming().duration);
    return currentTime == null || !round ? stands.current : ((Number(currentTime) % round) / round) * Number(moving.current!.id);
  }, []);
  const go = useCallback((x: number) => {
    stands.current = x;
    const run = moving.current;
    if (run) run.currentTime = (x / Number(run.id)) * Number(run.effect!.getComputedTiming().duration);
    else if (track.current) track.current.style.transform = `translateX(${-x}px)`;
  }, []);
  const hold = useCallback(() => {
    if (held.current.pointer || held.current.focus) moving.current?.pause();
    else moving.current?.play();
  }, []);

  const keys = items.map((x) => x.key).join('\n');
  useLayoutEffect(() => {
    if (!track.current || !list.current) return;
    const after = new Map([...list.current.children].map((li) => [(li as HTMLElement).dataset.key!, (li as HTMLElement).offsetLeft]));
    const x = runs ? samePlace(where(), lefts.current, after) % width.list : 0;
    lefts.current = after;
    moving.current?.cancel();
    moving.current = null;
    if (runs && !still && track.current.animate) {
      const letter = parseFloat(getComputedStyle(track.current).fontSize) || 16;
      moving.current = track.current.animate([{ transform: 'translateX(0)' }, { transform: `translateX(${-width.list}px)` }], {
        id: String(width.list),
        duration: (width.list / (speed * letter)) * 1000,
        iterations: Infinity,
      });
      track.current.style.transform = '';
    }
    go(x);
    hold();
  }, [keys, runs, still, speed, width, where, go, hold]);
  useEffect(() => () => moving.current?.cancel(), []);

  useEffect(() => {
    if (!runs || !still) return;
    const timer = window.setInterval(() => {
      if (held.current.pointer || held.current.focus) return;
      const all = [...lefts.current.values()];
      go(all.find((left) => left > stands.current + 1) ?? 0);
    }, STAND_MS);
    return () => window.clearInterval(timer);
  }, [runs, still, go]);

  /** An item that is reached with the keyboard has to be seen whole. */
  const found = (e: FocusEvent) => {
    held.current.focus = true;
    hold();
    const li = (e.target as HTMLElement).closest('li');
    if (!runs || !li || !list.current?.contains(li)) return;
    const x = where();
    if (li.offsetLeft < x || li.offsetLeft + li.offsetWidth > x + width.view) go(li.offsetLeft);
  };
  return (
    <section className={css.band} aria-label={label}>
      <h2>{short}</h2>
      {empty ? (
        <p>{none}</p>
      ) : (
        <div
          ref={view}
          className={css.view}
          onPointerEnter={(e) => {
            held.current.pointer = e.pointerType === 'mouse';
            hold();
          }}
          onPointerLeave={() => {
            held.current.pointer = false;
            hold();
          }}
          onFocus={found}
          onBlur={() => {
            held.current.focus = false;
            hold();
          }}
        >
          <div ref={track} className={css.track}>
            {[false, true].slice(0, runs ? 2 : 1).map((copy) => (
              <ul key={String(copy)} ref={copy ? undefined : list} aria-hidden={copy || undefined}>
                {items.map((x) => (
                  <li key={x.key} data-key={x.key}>
                    {x.show(copy)}
                  </li>
                ))}
              </ul>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
