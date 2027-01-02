// Wall mode (`?kiosk=1`, plan 15 step 22): a page for a screen nobody touches. No menu, larger type,
// pages in turn, polling also while the tab is hidden, the screen kept awake, and a clear line when
// the connection is lost or the newest data are older than they should be.
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { useGo } from '../components/Link';
import { useMe, useReady } from '../api/queries';
import { hasRole } from '../auth';
import { formatAge } from '../format';
import { FootPlace } from './Foot';
import css from './Wall.module.css';

/** The pages a wall shows in turn, by name; `cycle=` in the address chooses others, `cycle=none` none. */
const PATHS: Record<string, string> = { status: '/ops', overview: '/', map: '/map', alerts: '/alerts' };
/** `d:rivers` in `cycle=` is the dashboard `rivers`. */
const pathOf = (name: string): string | undefined =>
  PATHS[name] ?? (/^d:[a-z0-9-]+$/.test(name) ? `/dashboards/${name.slice(2)}` : undefined);
const DEFAULT_CYCLE = ['overview', 'alerts', 'map', 'status'];
/** Newest data older than this: the line says the data are stale. */
const STALE_S = 30 * 60;
/** How often a screen asks whether a newer version of the application was deployed. */
const VERSION_MS = 5 * 60_000;

const ENTRY = /\/assets\/index-[\w-]+\.js/;
/** Whether the server has another version than the one that runs here. Any doubt (no answer, a build half
 * written) means no: the next question comes in five minutes. */
async function isOutdated(): Promise<boolean> {
  const mine = [...document.scripts].map((s) => ENTRY.exec(s.src)?.[0]).find(Boolean);
  if (!mine) return false;
  try {
    const page = await fetch('/', { cache: 'no-store' });
    const theirs = page.ok ? ENTRY.exec(await page.text())?.[0] : undefined;
    if (!theirs || theirs === mine) return false;
    return (await fetch(theirs)).ok; // not HEAD, which the server refuses; the reload finds it in the cache
  } catch {
    return false;
  }
}

export function isWall(search: string): boolean {
  return new URLSearchParams(search).get('kiosk') === '1';
}

/** What a screen nobody touches needs: it polls while hidden, stays awake and asks again when the connection
 * is back, and it loads itself again when a newer version was deployed. Gives the line to show when the connection is lost or the newest data are too old, else null. */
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

  // nobody is there to reload it after a deployment
  useEffect(() => {
    const timer = setInterval(() => void isOutdated().then((yes) => yes && window.location.reload()), VERSION_MS);
    return () => clearInterval(timer);
  }, []);

  const lag = ready.data?.loader_lag_s;
  return !online || ready.isError
    ? t('wall.offline')
    : lag != null && lag > STALE_S
      ? t('wall.stale', { age: formatAge(lag, i18n.language) })
      : null;
}

export function Wall({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useGo();
  const operator = hasRole(useMe().data, 'operator');
  const params = new URLSearchParams(location.search);
  const cycle = (params.get('cycle') ?? DEFAULT_CYCLE.join(',')).split(',').filter(
    // the board of the system is for operators
    (name) => pathOf(name) !== undefined && (name !== 'status' || operator),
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
      <FootPlace className={css.foot} />
    </div>
  );
}
