// The frame around every page: the navigation on the left, and at its foot the person with a menu
// for the language, the theme and leaving. On a narrow screen the navigation folds under a bar.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { matchPath, Outlet, useLocation } from 'react-router';

import { Link, NavLink } from '../components/Link';
import { useAlerts, useExpected, useLogout, useMe, useMissing, useStatus } from '../api/queries';
import { useWaiting } from '../api/refused';
import { codePath, hasRole } from '../auth';
import { useOfficial } from '../components/alerts/useOfficial';
import { useIncidents } from '../components/board/useIncidents';
import { troubleOf } from '../components/status/trouble';
import { useNarrow, useTheme } from '../hooks';
import { LANGUAGE_NAMES, LANGUAGES, switchLanguage } from '../i18n';
import type { Page } from '../pages';
import { HelperButton, HelperPanel } from '../components/chat/Helper';
import { Icon } from './icons';
import { BarNews, NewsCount, NewsList, useUnread } from './News';
import css from './Shell.module.css';
import { isWall, Wall } from './Wall';

export function Mark() {
  return (
    <svg className={css.mark} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="currentColor" />
      <path
        d="M6 19.5c2.6-6.5 5.2-6.5 7-1.6s4.4 4.9 7-1.6 3.8-4.9 6-3.3"
        stroke="#fff"
        strokeWidth="2.4"
        fill="none"
        strokeLinecap="round"
      />
    </svg>
  );
}

/** Parts of the page that the API refused for now are still loading, which else nobody could tell from a slow page. */
function Waiting() {
  const { t } = useTranslation();
  return useWaiting() ? (
    <p className={css.waiting} role="status">
      {t('state.waiting')}
    </p>
  ) : null;
}

function initials(login: string): string {
  const parts = login.split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '?') + (parts[1]?.[0] ?? '')).toUpperCase();
}

/** The person's menu: the account, for an admin people and groups, language, theme and leaving. Closes on Escape and outside. */
function Account({ news }: { news: number }) {
  const { t, i18n } = useTranslation();
  const me = useMe();
  const logout = useLogout();
  const narrow = useNarrow(); // there the bar has the news
  const unread = narrow ? 0 : news;
  const [theme, setTheme] = useTheme();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const location = useLocation();
  const here = location.pathname + location.search;
  const person = me.data && !me.data.anonymous ? me.data : undefined;

  useEffect(() => {
    if (!open) return;
    const away = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => event.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', away, true);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', away, true);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);

  return (
    <div className={css.account} ref={box}>
      {open && (
        <div className={css.pop} id="account-menu" data-news={(!narrow && person?.via === 'session') || undefined}>
          {!narrow && person?.via === 'session' && (
            <section aria-labelledby="menu-news">
              <h2 id="menu-news" className={css.popTitle}>
                {t('news.title')}
              </h2>
              <NewsList onLeave={() => setOpen(false)} />
            </section>
          )}
          {person && (
            <div className={css.popHead}>
              <strong>{person.login}</strong>
              <span>
                {person.role && t(`user.role.${person.role}`)}
                {person.org && person.org !== '-' ? `, ${person.org}` : ''}
              </span>
            </div>
          )}
          {person && (
            <Link to="/account" className={css.popItem} onClick={() => setOpen(false)}>
              <Icon name="person" size={16} />
              {t('account.title')}
            </Link>
          )}
          {hasRole(me.data, 'admin') && (
            <Link to="/people" className={css.popItem} onClick={() => setOpen(false)}>
              <Icon name="people" size={16} />
              {t('people.title')}
            </Link>
          )}
          <div className={css.popRow}>
            <span className={css.popLabel}>
              <Icon name="globe" size={16} />
              {t('header.language')}
            </span>
            <div className={css.segmented} role="group" aria-label={t('header.language')}>
              {LANGUAGES.map((lang) => (
                <button
                  key={lang}
                  type="button"
                  lang={lang}
                  aria-pressed={i18n.language === lang}
                  onClick={() => void switchLanguage(lang)}
                >
                  {LANGUAGE_NAMES[lang]}
                </button>
              ))}
            </div>
          </div>
          <button type="button" className={css.popItem} onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>
            <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={16} />
            {theme === 'dark' ? t('header.toLight') : t('header.toDark')}
          </button>
          {person && (
            <button
              type="button"
              className={css.popItem}
              disabled={logout.isPending}
              onClick={() => {
                setOpen(false);
                logout.mutate();
              }}
            >
              <Icon name="out" size={16} />
              {t('user.logout')}
            </button>
          )}
        </div>
      )}
      {person ? (
        <button
          type="button"
          className={css.me}
          aria-expanded={open}
          aria-controls="account-menu"
          aria-label={[t('user.menu', { login: person.login }), unread > 0 && t('news.titleNew', { count: unread })].filter(Boolean).join(', ')}
          onClick={() => setOpen((was) => !was)}
        >
          <span className={css.avatar} aria-hidden="true">
            {initials(person.login ?? '?')}
            <NewsCount n={unread} />
          </span>
          <span className={css.meText}>
            <strong>{person.login}</strong>
            <span>{person.role && t(`user.role.${person.role}`)}</span>
          </span>
          <Icon name="chevron" size={16} />
        </button>
      ) : (
        <div className={css.guest}>
          <Link className={css.login} to={`/login?next=${encodeURIComponent(here)}`} title={t('user.login')}>
            <Icon name="in" size={18} />
            <span className={css.label}>{t('user.login')}</span>
          </Link>
          <button
            type="button"
            className={css.settings}
            aria-expanded={open}
            aria-controls="account-menu"
            aria-label={t('user.settings')}
            onClick={() => setOpen((was) => !was)}
          >
            <Icon name="globe" size={18} />
          </button>
        </div>
      )}
    </div>
  );
}

const NAV_KEY = 'soca-nav';

export interface MenuItem {
  to: string;
  /** Only this very address is the item's own, not those under it. */
  end?: boolean;
  icon: string;
  label: string;
  badge?: (mini: boolean) => ReactNode;
}

interface FrameProps {
  /** Where the mark leads, and what stands beside it. */
  home: string;
  mark?: ReactNode;
  tagline: string;
  /** On a narrow screen the bar has room for one name. */
  barName?: string;
  items: MenuItem[];
  /** Under the menu. */
  foot?: ReactNode;
  /** The helper answers about the whole country. */
  helper?: boolean;
  children: ReactNode;
}

/** The menu, the person and the page. */
export function Frame({ home, mark = <Mark />, tagline, barName, items, foot, helper = false, children }: FrameProps) {
  const { t } = useTranslation();
  const me = useMe();
  const [menuOpen, setMenuOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  // the menu can be minimized to its icons; the choice is kept in the browser
  const [small, setMini] = useState(() => localStorage.getItem(NAV_KEY) === 'mini');
  useEffect(() => localStorage.setItem(NAV_KEY, small ? 'mini' : 'full'), [small]);
  // on a narrow screen the menu opens over the page, with its words
  const narrow = useNarrow();
  const unread = useUnread();
  const mini = narrow ? false : small;
  const location = useLocation();
  const here = location.pathname + location.search;
  const person = me.data && !me.data.anonymous ? me.data : undefined;
  const chat = helper && person?.chat === true;

  return (
    <div className={css.shell}>
      <aside className={css.side} data-open={menuOpen || undefined} data-mini={mini || undefined}>
        <Link to={home} className={css.brand} onClick={() => setMenuOpen(false)}>
          {mark}
          <span className={css.brandText}>
            <span className={css.name}>{t('app.name')}</span>
            <span className={css.tagline}>{tagline}</span>
          </span>
        </Link>
        <nav id="main-nav" className={css.nav} aria-label={t('nav.label')} hidden={items.length === 0}>
          <ul>
            {items.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  onClick={() => setMenuOpen(false)}
                  title={mini ? item.label : undefined}
                  className={({ isActive }) => (isActive ? css.active : undefined)}
                >
                  <Icon name={item.icon} />
                  <span className={css.label}>{item.label}</span>
                  {item.badge?.(mini)}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <button
          type="button"
          className={css.minimize}
          aria-pressed={mini}
          onClick={() => setMini((m) => !m)}
          title={t(mini ? 'nav.expand' : 'nav.minimize')}
        >
          <Icon name="collapse" size={18} />
          <span className={css.label}>{t(mini ? 'nav.expand' : 'nav.minimize')}</span>
        </button>
        {foot}
        <Account news={unread} />
      </aside>

      <div className={css.main}>
        <header className={css.bar}>
          <button
            type="button"
            className={css.menuButton}
            aria-expanded={menuOpen}
            aria-controls="main-nav"
            onClick={() => setMenuOpen((open) => !open)}
          >
            <Icon name="menu" />
            <span>{t('nav.toggle')}</span>
          </button>
          <Link to={home} className={css.barBrand}>
            {mark}
            <span className={css.name}>{barName ?? t('app.name')}</span>
          </Link>
          {narrow && <HelperButton bar on={chat} open={asking} setOpen={setAsking} />}
          {narrow && person && <BarNews who={initials(person.login ?? '?')} unread={unread} />}
        </header>
        {person?.pending_role && (
          <p className={css.notice} role="status">
            {t('secondFactor.notice', { role: t(`user.role.${person.pending_role}`) })}{' '}
            <Link to={codePath(here)}>{t('secondFactor.action')}</Link>
          </p>
        )}
        <main className={css.content}>
          <Waiting />
          {children}
        </main>
      </div>
      {!narrow && <HelperButton on={chat} open={asking} setOpen={setAsking} />}
      <HelperPanel on={chat} open={asking} setOpen={setAsking} />
    </div>
  );
}

/** The frame of the whole site: its pages, those that the person may open. */
export function Shell({ pages }: { pages: Page[] }) {
  const { t } = useTranslation();
  const me = useMe();
  const location = useLocation();
  if (pages.some((page) => page.bare && matchPath(`/${page.path}`, location.pathname))) return <Outlet />;
  if (isWall(location.search))
    return (
      <Wall>
        <Outlet />
      </Wall>
    );
  const items: MenuItem[] = [
    ...(me.data?.orgs ?? []).map((org) => ({ to: `/org/${encodeURIComponent(org.slug)}`, icon: 'org', label: org.title })),
    ...pages
      .filter((page) => page.label && hasRole(me.data, page.least))
      .map((page) => ({
        to: `/${page.path}`,
        end: page.path === '',
        icon: page.icon ?? 'situation',
        label: t(page.label!),
        badge: page.path === 'alerts' ? (mini: boolean) => <AlertCount mini={mini} /> : page.path === 'ops' ? (mini: boolean) => <TroubleCount mini={mini} /> : undefined,
      })),
  ];
  return (
    <Frame home="/" tagline={t('app.tagline')} items={items} helper>
      <Outlet />
    </Frame>
  );
}

/** Beside "Operations" in the menu: how many parts of the system need attention (red when one is broken), as
 * the heading of that page says. A system that does not answer is a "!". */
function TroubleCount({ mini }: { mini: boolean }) {
  const { t, i18n } = useTranslation();
  const status = useStatus();
  const { count, state } = status.data ? troubleOf(status.data) : { count: 0, state: 'ok' };
  const silent = status.isError;
  // the rules' alerts on sensors and sources, as the status page lists them: about the data, so here and not
  // beside Alerts, and apart from the parts of the system in trouble
  // what is missing counts by station or source, not by measurement
  const system = useAlerts(['system'], i18n.language).data?.items.length ?? 0;
  const faults = system + (useMissing(i18n.language).data?.count ?? 0);
  if (!silent && count === 0 && faults === 0) return null;
  const short = (n: number) => (n > 99 ? '99+' : n);
  const trouble = silent ? t('status.silent') : count > 0 ? t('status.attention', { count }) : null;
  const words = [trouble, faults > 0 ? t('faults.count', { count: faults }) : null].filter(Boolean).join(', ');
  const alarm = silent || state === 'critical' || undefined;
  return (
    <span className={css.badges} title={words}>
      {(silent || count > 0) && (
        <span className={css.badge} data-of="system" data-alarm={alarm} aria-hidden="true">
          {silent ? '!' : short(mini ? count + faults : count)}
        </span>
      )}
      {faults > 0 && !(mini && (silent || count > 0)) && (
        <span className={css.badge} data-of="faults" aria-hidden="true">
          {short(faults)}
        </span>
      )}
      <span className={css.hiddenText}>{words}</span>
    </span>
  );
}

/** Beside "Alerts" in the menu: how many official warnings there are, how many
 * alerts are open (both red when one is an alarm), for operators how many values look wrong, how many the forecasts expect and how
 * many incidents the last day had. Where the menu is only icons there is room for one number, their sum. */
function AlertCount({ mini }: { mini: boolean }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const open = useAlerts(['hazard'], lang).data?.items ?? [];
  const operator = hasRole(useMe().data, 'operator');
  const wrong = useAlerts(['values'], lang, operator).data?.items ?? [];
  const expected = useExpected(lang).data?.items.length ?? 0;
  const incidents = useIncidents().items.length;
  const official = useOfficial().groups;
  const counts = [
    { of: 'official', n: official.length, text: t('official.count', { count: official.length }) },
    { of: 'open', n: open.length, text: t('alerts.count', { count: open.length, n: open.length }) },
    { of: 'values', n: wrong.length, text: t('alerts.values', { count: wrong.length }) },
    { of: 'expected', n: expected, text: t('expected.count', { count: expected }) },
    { of: 'incidents', n: incidents, text: t('incidents.count', { count: incidents }) },
  ].filter((c) => c.n > 0);
  if (counts.length === 0) return null;
  const short = (n: number) => (n > 99 ? '99+' : n);
  const words = counts.map((c) => c.text).join(', ');
  const alarms: Record<string, boolean> = {
    open: open.some((a) => a.level === 'alarm'),
    values: wrong.some((a) => a.level === 'alarm'),
    official: official.some(([o]) => o!.severity === 3),
  };
  const alarm = alarms.open || alarms.official || alarms.values || undefined;
  return (
    <span className={css.badges} title={words}>
      {mini ? (
        <span className={css.badge} data-of={counts[0]!.of} data-alarm={alarm} aria-hidden="true">
          {short(counts.reduce((sum, c) => sum + c.n, 0))}
        </span>
      ) : (
        counts.map((c) => (
          <span
            key={c.of}
            className={css.badge}
            data-of={c.of}
            data-alarm={alarms[c.of] || undefined}
            title={c.text}
            aria-hidden="true"
          >
            {short(c.n)}
          </span>
        ))
      )}
      <span className={css.hiddenText}>{words}</span>
    </span>
  );
}
