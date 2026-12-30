import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';

/** The time, renewed every `everyMs`, so that ages on the page do not stand still. */
export function useNow(everyMs = 30_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(timer);
  }, [everyMs]);
  return now;
}

export type Theme = 'dark' | 'light';
const KEY = 'soca-dt.theme';
const listeners = new Set<() => void>();

function current(): Theme {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

/** Before the first paint: the stored choice, else what the system prefers. */
export function initTheme(): void {
  let theme: string | null = null;
  try {
    theme = window.localStorage.getItem(KEY);
  } catch {
    // no storage: the system's preference
  }
  if (theme !== 'light' && theme !== 'dark') {
    theme = window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  document.documentElement.dataset.theme = theme;
}

export function useTheme(): [Theme, (theme: Theme) => void] {
  const theme = useSyncExternalStore((notify) => {
    listeners.add(notify);
    return () => listeners.delete(notify);
  }, current);
  const set = (next: Theme) => {
    document.documentElement.dataset.theme = next;
    try {
      window.localStorage.setItem(KEY, next);
    } catch {
      // not kept
    }
    listeners.forEach((notify) => notify());
  };
  return [theme, set];
}

const NARROW = '(max-width: 899px)';
/** Whether the screen is too narrow for the menu beside the page (the same width as in `Shell.module.css`). */
export function useNarrow(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia?.(NARROW);
      query?.addEventListener('change', changed);
      return () => query?.removeEventListener('change', changed);
    },
    () => window.matchMedia?.(NARROW)?.matches ?? false,
  );
}

/** The width of an element, for a drawing that fills it. */
export function useWidth() {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(900);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const seen = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width));
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  return [box, width] as const;
}
