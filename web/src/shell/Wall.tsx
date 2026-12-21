// Wall mode (`?kiosk=1`, plan 15 step 22): a page for a screen nobody touches. No menu, larger type,
// pages in turn, polling also while the tab is hidden, the screen kept awake, and a clear line when
// the connection is lost or the newest data are older than they should be.
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation, useNavigate } from 'react-router';

import { useMe, useReady } from '../api/queries';
import { hasRole } from '../auth';
import { formatAge } from '../format';
import css from './Wall.module.css';

/** The pages a wall shows in turn, by name; `cycle=` in the address chooses others, `cycle=none` none. */
const PATHS: Record<string, string> = { status: '/', overview: '/now', map: '/map', alerts: '/alerts' };
/** `d:rivers` in `cycle=` is the dashboard `rivers`. */
const pathOf = (name: string): string | undefined =>
  PATHS[name] ?? (/^d:[a-z0-9-]+$/.test(name) ? `/dashboards/${name.slice(2)}` : undefined);
const DEFAULT_CYCLE = ['status', 'overview', 'alerts', 'map'];
/** Newest data older than this: the line says the data are stale. */
const STALE_S = 30 * 60;

export function isWall(search: string): boolean {
  return new URLSearchParams(search).get('kiosk') === '1';
}

/** What a screen nobody touches needs: it polls while hidden, stays awake and asks again when the connection
 * is back. Gives the line to show when the connection is lost or the newest data are too old, else null. */
export function useWatch(): string | null {
  const { t, i18n } = useTranslation();
  const client = useQueryClient();
  const ready = useReady();
  const [online, setOnline] = useState(() => navigator.onLine);

  // a wall polls whether it is looked at or not (plan 15, pitfalls)
  useEffect(() => {
    const before = client.getDefaultOptions();
    client.setDefaultOptions({ ...before, queries: { ...before.queries, refetchIntervalInBackground: true } });
    return () => client.setDefaultOptions(before);
  }, [client]);

  // the screen stays on; the connection is watched
  useEffect(() => {
    let lock: { release: () => Promise<void> } | undefined;
    const wake = (navigator as Navigator & { wakeLock?: { request: (t: 'screen') => Promise<typeof lock> } }).wakeLock;
    const take = () =>
      void wake?.request('screen').then(
        (l) => (lock = l),
        () => undefined,
      );
    take();
    const visible = () => document.visibilityState === 'visible' && take();
    const up = () => {
      setOnline(true);
      void client.refetchQueries({ type: 'active' });
    };
    const down = () => setOnline(false);
    document.addEventListener('visibilitychange', visible);
    window.addEventListener('online', up);
    window.addEventListener('offline', down);
    return () => {
      void lock?.release();
      document.removeEventListener('visibilitychange', visible);
      window.removeEventListener('online', up);
      window.removeEventListener('offline', down);
    };
  }, [client]);

  const lag = ready.data?.loader_lag_s;
  return !online || ready.isError
    ? t('wall.offline')
    : lag != null && lag > STALE_S
      ? t('wall.stale', { age: formatAge(lag, i18n.language) })
      : null;
}

export function Wall({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const insider = hasRole(useMe().data, 'viewer');
  const params = new URLSearchParams(location.search);
  const cycle = (params.get('cycle') ?? DEFAULT_CYCLE.join(',')).split(',').filter(
    // a screen where nobody is logged in has no board of the system
    (name) => pathOf(name) !== undefined && (name !== 'status' || insider),
  );
  const every = Math.max(15, Number(params.get('every')) || 60);

  // pages in turn, keeping the wall's settings in the address
  const search = location.search;
  const here = location.pathname;
  useEffect(() => {
    if (cycle.length < 2) return;
    const id = window.setTimeout(() => {
      const at = cycle.findIndex((name) => pathOf(name) === here);
      const next = cycle[(at + 1) % cycle.length]!;
      const keep = new URLSearchParams(search);
      for (const key of [...keep.keys()]) if (!['kiosk', 'cycle', 'every'].includes(key)) keep.delete(key);
      void navigate(`${pathOf(next)}?${keep.toString()}`);
    }, every * 1000);
    return () => window.clearTimeout(id);
  }, [cycle.join(), every, here, search, navigate]); // eslint-disable-line react-hooks/exhaustive-deps

  const problem = useWatch();

  return (
    <div className={css.wall}>
      {problem && (
        <p className={css.banner} role="alert">
          {problem}
        </p>
      )}
      <main className={css.content}>{children}</main>
    </div>
  );
}
