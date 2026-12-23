// The dark map, painted in one loop outside of React. The words on it are HTML over the canvas.
import { useEffect, useMemo, useRef } from 'react';

import { useMapBase, useMapGrid } from '../../api/queries';
import { HEIGHT, pathOf, project, WIDTH } from '../../components/overview/geo';
import { useWidth } from '../buoy/parts';
import { useWords } from '../radiation/words';
import { useStill } from '../through/still';
import { COUNTRIES, type Country } from './data';
import { crossing, GATES, ground, pace, plant, radiusOf, stream, type PlantNow } from './map';
import css from './power.module.css';

export interface PlantShown {
  entity: number;
  colour: string;
  now: number | null;
}
export interface LineShown {
  entity: number;
  /** Above 0 out of Slovenia where `out` is known, else without a sign. */
  mw: number | null;
  out: string | null;
}
interface Props {
  /** Above 0 out of Slovenia; null where there is no value at this time. */
  borders: Partial<Record<Country, number | null>>;
  plants?: readonly PlantShown[];
  lines?: readonly LineShown[];
  label: string;
}

export function PowerMap({ borders, plants = [], lines, label }: Props) {
  const { t, num } = useWords();
  const { ref, width } = useWidth();
  const still = useStill();
  const base = useMapBase().data;
  const grid = useMapGrid(true).data;
  const height = Math.round((width * HEIGHT) / WIDTH);
  const canvas = useRef<HTMLCanvasElement>(null);

  const signs = useMemo((): (PlantNow & { name: string; entity: number })[] => {
    if (lines) return [];
    const now = new Map(plants.map((p) => [p.entity, p]));
    return (grid?.plants ?? []).map((p) => {
      const [x, y] = project(p.lon, p.lat);
      const mine = now.get(p.entity_id);
      return { x, y, kind: p.plant_kind ?? '', colour: mine?.colour ?? '', most: p.power_mw ?? null, now: mine ? mine.now : undefined, name: p.name, entity: p.entity_id };
    });
  }, [grid, plants, lines]);
  const wires = useMemo(
    () =>
      new Map(
        lines &&
          (grid?.lines ?? []).map((l) => [l.entity_id, { path: typeof Path2D === 'undefined' ? null : new Path2D(pathOf(l.geometry)), ends: { AT: crossing(l.geometry, 'AT'), HR: crossing(l.geometry, 'HR') } as Record<string, ReturnType<typeof crossing>> }]),
      ),
    [grid, lines],
  );

  const aim = useRef({ borders, signs, lines, wires });
  const wake = useRef(() => {});
  useEffect(() => {
    aim.current = { borders, signs, lines, wires };
    wake.current();
  }, [borders, signs, lines, wires]);

  const quiet = !!lines;
  useEffect(() => {
    const el = canvas.current;
    const g = el?.getContext('2d');
    if (!el || !g || width <= 0) return;
    const dense = Math.min(2, window.devicePixelRatio || 1);
    const k = (width / WIDTH) * dense;
    [el.width, el.height] = [Math.round(width * dense), Math.round(height * dense)];
    const under = document.createElement('canvas');
    [under.width, under.height] = [el.width, el.height];
    const u = under.getContext('2d');
    if (!u) return;
    u.setTransform(k, 0, 0, k, 0, 0);
    ground(u, base, grid, quiet);
    let [frame, last, t, seen] = [0, performance.now(), 3, true];
    // what is shown glides to what is known; each stream has its own way behind it
    const shown = new Map<string, number>();
    const run = new Map<string, number>();
    const glide = (key: string, to: number, s: number) => {
      const from = shown.get(key) ?? to;
      const v = still ? to : from + (to - from) * Math.min(1, s * 5);
      shown.set(key, v);
      run.set(key, (run.get(key) ?? 0) + s * pace(v));
      return v;
    };
    const paint = (s: number) => {
      const now = aim.current;
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.drawImage(under, 0, 0);
      g.setTransform(k, 0, 0, k, 0, 0);
      g.lineCap = g.lineJoin = 'round';
      for (const l of now.lines ?? []) {
        const wire = now.wires.get(l.entity);
        if (!wire?.path || l.mw === null) continue;
        const v = glide(`l${l.entity}`, l.mw, s);
        g.strokeStyle = 'rgba(127,227,255,0.9)';
        g.shadowColor = '#7fe3ff';
        g.shadowBlur = 8;
        g.lineWidth = 1.4 + 9 * Math.sqrt(Math.min(1, Math.abs(v) / 1200));
        g.stroke(wire.path);
        g.shadowBlur = 0;
        const end = l.out ? wire.ends[l.out] : null;
        if (end) stream(g, end.from, end.to, v, run.get(`l${l.entity}`)!, 0.85);
      }
      if (!now.lines)
        for (const c of COUNTRIES) {
          const mw = now.borders[c];
          if (mw != null) stream(g, GATES[c].from, GATES[c].to, glide(c, mw, s), run.get(c) ?? 0);
        }
      // the largest first, so that none hides a smaller one
      for (const p of [...now.signs].sort((a, b) => (b.most ?? 0) - (a.most ?? 0))) plant(g, p.now ? { ...p, now: glide(`p${p.entity}`, p.now, s) } : p, t, still);
    };
    const step = (ms: number) => {
      const s = Math.min(0.1, (ms - last) / 1000);
      last = ms;
      t += s;
      paint(s);
      frame = requestAnimationFrame(step);
    };
    const start = () => {
      cancelAnimationFrame(frame);
      last = performance.now();
      if (still) paint(0);
      else if (seen) frame = requestAnimationFrame(step);
    };
    wake.current = () => still && start();
    const watch = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(([e]) => {
      seen = !!e?.isIntersecting;
      start();
    });
    watch?.observe(el);
    start();
    return () => {
      watch?.disconnect();
      cancelAnimationFrame(frame);
      wake.current = () => {};
    };
  }, [width, height, still, base, grid, quiet]);

  const place = (x: number, y: number) => ({ left: `${(100 * x) / WIDTH}%`, top: `${(100 * y) / HEIGHT}%` });
  return (
    <div ref={ref} className={css.map} role="img" aria-label={label}>
      {width > 0 && (
        <>
          <canvas ref={canvas} style={{ width, height }} aria-hidden="true" />
          {COUNTRIES.filter((c) => borders[c] !== undefined).map((c) => {
            const mw = borders[c]!;
            return (
              <p key={c} className={css.gate} data-at={c}>
                <span>{t(`power.country.${c}`)}</span>
                {mw !== null && <strong>{t('power.mw', { v: num(Math.abs(mw)) })}</strong>}
                <small>{mw === null ? t('power.noValue') : t(Math.abs(mw) < 1 ? 'power.none' : mw > 0 ? 'power.out' : 'power.in')}</small>
              </p>
            );
          })}
          {signs
            .filter((p) => p.now !== undefined)
            .map((p) => (
              <p key={p.entity} className={css.sign} style={{ ...place(p.x, p.y), ['--off' as string]: `${((radiusOf(Math.max(p.most ?? 0, Math.abs(p.now ?? 0))) * width) / WIDTH + 7).toFixed(1)}px` }} data-side={p.x > 700 ? 'left' : undefined}>
                <span>{p.name.replace('Nuclear power plant Krško', t('power.krsko'))}</span> <strong>{p.now == null ? '–' : num(p.now)}</strong>
              </p>
            ))}
        </>
      )}
    </div>
  );
}
