import { useEffect, useState, useSyncExternalStore } from 'react';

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
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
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
    theme = window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }
  document.documentElement.dataset.theme = theme;
}

export function useTheme(): [Theme, (theme: Theme) => void] {
  const theme = useSyncExternalStore(
    (notify) => {
      listeners.add(notify);
      return () => listeners.delete(notify);
    },
    current,
  );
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
