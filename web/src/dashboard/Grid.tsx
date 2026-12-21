// The widgets on their grid; in the editor each has a handle to move it and a corner to resize it,
// for the mouse, a finger and the arrow keys.
import { useRef, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react';
import { useTranslation } from 'react-i18next';

import type { DashboardSpec, DashboardWidget } from '../api/queries';
import { CreditsBelow } from '../components/Attribution';
import css from './dashboard.module.css';
import { useSeen } from './inView';
import { COLUMNS, moveTo, resizeTo, type Place } from './layout';
import type { Filters } from './spec';
import { tonesOf } from './tones';
import { Widget } from './widgets';

/** The height of a row and the gap between two, as in dashboard.module.css. */
const ROW = 64;
const GAP = 16;

type Way = 'move' | 'size';
const STEPS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

export interface Editing {
  selected: string | null;
  onSelect: (id: string) => void;
  onLayout: (layout: Place[]) => void;
}

/** The row past the neighbour above or below: moved by a single row, a widget would only rise back. */
function past(layout: Place[], p: Place, down: boolean): number {
  const beside = layout.filter((q) => q.id !== p.id && q.x < p.x + p.w && p.x < q.x + q.w);
  if (down) {
    const below = beside.filter((q) => q.y >= p.y + p.h).map((q) => q.y + q.h);
    return below.length ? Math.min(...below) : p.y;
  }
  const above = beside.filter((q) => q.y + q.h <= p.y).map((q) => q.y);
  return above.length ? Math.max(...above) : 0;
}

/** The series whose newest value a widget shows as a number. */
function numbersOf(spec: DashboardSpec): number[] {
  const ids = spec.layout.flatMap((p) => {
    const w = spec.widgets[p.id];
    return w?.type === 'stat' && !w.count && w.series ? [w.series] : [];
  });
  return [...new Set(ids)].sort((a, b) => a - b);
}

/** The widget from the moment it comes into view. */
function InTime(props: { widget: DashboardWidget; filters: Filters; numbers: number[] }) {
  const { ref, seen } = useSeen<HTMLDivElement>();
  return seen ? <Widget {...props} /> : <div ref={ref} className={css.unseen} />;
}

export function Grid({ spec, filters, editing, picture }: {
  spec: DashboardSpec;
  filters: Filters;
  editing?: Editing;
  /** A picture of it: drawn whole at once, and as wide on a telephone as on a desk. */
  picture?: boolean;
}) {
  const { t } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: string; way: Way; x: number; y: number; from: Place[] } | null>(null);

  const numbers = numbersOf(spec);
  const tones = tonesOf(spec);

  const begin = (way: Way, id: string) => (e: PointerEvent<HTMLButtonElement>) => {
    e.currentTarget.setPointerCapture?.(e.pointerId);
    drag.current = { id, way, x: e.clientX, y: e.clientY, from: spec.layout };
    editing?.onSelect(id);
  };
  const go = (e: PointerEvent) => {
    const d = drag.current;
    const p = d?.from.find((q) => q.id === d.id);
    if (!d || !p || !box.current) return;
    const dx = Math.round((e.clientX - d.x) / ((box.current.clientWidth + GAP) / COLUMNS));
    const dy = Math.round((e.clientY - d.y) / (ROW + GAP));
    editing?.onLayout(
      d.way === 'move' ? moveTo(d.from, d.id, p.x + dx, p.y + dy) : resizeTo(d.from, d.id, p.w + dx, p.h + dy),
    );
  };
  const end = () => {
    drag.current = null;
  };
  const keys = (way: Way, p: Place) => (e: KeyboardEvent) => {
    const step = STEPS[e.key];
    if (!step) return;
    e.preventDefault();
    const [dx, dy] = step;
    editing?.onLayout(
      way === 'size'
        ? resizeTo(spec.layout, p.id, p.w + dx, p.h + dy)
        : moveTo(spec.layout, p.id, p.x + dx, dy === 0 ? p.y : past(spec.layout, p, dy > 0)),
    );
  };
  const dragging = { onPointerMove: go, onPointerUp: end, onPointerCancel: end };

  return (
    <CreditsBelow>
    <div ref={box} className={css.grid} data-editing={editing ? true : undefined} data-picture={picture || undefined}>
      {spec.layout.map((p) => {
        const w = spec.widgets[p.id];
        if (!w) return null;
        const name = t(`dashboard.types.${w.type}`);
        return (
          <section
            key={p.id}
            className={css.widget}
            data-type={w.type}
            data-selected={editing?.selected === p.id || undefined}
            style={
              {
                gridColumn: `${p.x + 1} / span ${p.w}`,
                gridRow: `${p.y + 1} / span ${p.h}`,
                '--tone': tones.get(p.id),
              } as CSSProperties
            }
          >
            {editing && (
              <button
                type="button"
                className={css.handle}
                aria-pressed={editing.selected === p.id}
                aria-label={t('dashboardEditor.move', { name })}
                onPointerDown={begin('move', p.id)}
                {...dragging}
                onClick={() => editing.onSelect(p.id)}
                onKeyDown={keys('move', p)}
              >
                <span className={css.grip} />
                <span>{name}</span>
              </button>
            )}
            {/* while it is edited a click chooses the widget, it does not follow its links */}
            <div className={css.inside} inert={editing ? true : undefined}>
              {picture ? (
                <Widget widget={w} filters={filters} numbers={numbers} />
              ) : (
                <InTime widget={w} filters={filters} numbers={numbers} />
              )}
            </div>
            {editing && (
              <button
                type="button"
                className={css.corner}
                aria-label={t('dashboardEditor.resize', { name })}
                onPointerDown={begin('size', p.id)}
                {...dragging}
                onKeyDown={keys('size', p)}
              />
            )}
          </section>
        );
      })}
    </div>
    </CreditsBelow>
  );
}
