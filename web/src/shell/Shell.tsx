// The frame around every page: who you are, the language, the theme, where you can go.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, NavLink, Outlet, useLocation } from 'react-router';

import { useLogout, useMe } from '../api/queries';
import { hasRole, secondFactorUrl } from '../auth';
import { useTheme } from '../hooks';
import { LANGUAGE_NAMES, LANGUAGES } from '../i18n';
import type { Page } from '../pages';
import css from './Shell.module.css';

function Mark() {
  return (
    <svg className={css.mark} viewBox="0 0 32 32" aria-hidden="true">
      <path d="M5 20c3-8 6-8 8-2s5 6 8-2 4-6 6-4" stroke="currentColor" strokeWidth="2.5" fill="none" strokeLinecap="round" />
    </svg>
  );
}

export function Shell({ pages }: { pages: Page[] }) {
  const { t, i18n } = useTranslation();
  const me = useMe();
  const logout = useLogout();
  const [theme, setTheme] = useTheme();
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const here = location.pathname + location.search;
  const person = me.data && !me.data.anonymous ? me.data : undefined;
  const visible = pages.filter((page) => hasRole(me.data, page.least));

  return (
    <div className={css.shell}>
      <header className={css.header}>
        <button
          type="button"
          className={css.menuButton}
          aria-expanded={menuOpen}
          aria-controls="main-nav"
          onClick={() => setMenuOpen((open) => !open)}
        >
          {t('nav.toggle')}
        </button>
        <Link to="/" className={css.brand}>
          <Mark />
          <span className={css.name}>{t('app.name')}</span>
          <span className={css.tagline}>{t('app.tagline')}</span>
        </Link>
        <div className={css.tools}>
          <div className={css.languages} role="group" aria-label={t('header.language')}>
            {LANGUAGES.map((lang) => (
              <button
                key={lang}
                type="button"
                lang={lang}
                aria-pressed={i18n.language === lang}
                onClick={() => void i18n.changeLanguage(lang)}
              >
                {LANGUAGE_NAMES[lang]}
              </button>
            ))}
          </div>
          <button type="button" className={css.tool} onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>
            {theme === 'dark' ? t('header.toLight') : t('header.toDark')}
          </button>
          {person ? (
            <div className={css.user}>
              <span className={css.who}>
                {person.login}
                {person.role && <span className={css.role}>{t(`user.role.${person.role}`)}</span>}
              </span>
              <button type="button" className={css.tool} disabled={logout.isPending} onClick={() => logout.mutate()}>
                {t('user.logout')}
              </button>
            </div>
          ) : (
            <Link className={css.tool} to={`/login?next=${encodeURIComponent(here)}`}>
              {t('user.login')}
            </Link>
          )}
        </div>
      </header>

      {person?.pending_role && (
        <p className={css.notice} role="status">
          {t('secondFactor.notice', { role: t(`user.role.${person.pending_role}`) })}{' '}
          <a href={secondFactorUrl(import.meta.env.BASE_URL.replace(/\/$/, '') + here)}>{t('secondFactor.action')}</a>
        </p>
      )}

      <div className={css.body}>
        <nav id="main-nav" className={css.nav} aria-label={t('nav.label')} data-open={menuOpen || undefined}>
          <ul>
            {visible.map((page) => (
              <li key={page.path}>
                <NavLink to={`/${page.path}`} end={page.path === ''} onClick={() => setMenuOpen(false)}>
                  {t(page.label)}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <main className={css.content}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
