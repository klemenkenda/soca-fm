// The dashboards the reader may see as cards in groups, each with a picture (`Picture`), the situation board and the
// dashboard behind it among them, and the way to a new one for those who may make it. One request brings them all.
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useDashboards } from '../api/queries';
import { Answer } from '../components/states';
import css from '../dashboard/gallery.module.css';
import { Picture } from '../dashboard/Picture';
import page from './page.module.css';

/** The groups in their order; the last holds those whose document names none. */
const GROUPS = ['situation', 'environment', 'safety', 'infrastructure', 'system', 'other'] as const;

/** The page behind the board: a list beside a map. No photograph: its map has tiles whose credit nobody could read on a card. */
const SITUATION = [
  { type: 'alert_list', x: 0, y: 0, w: 4, h: 10 },
  { type: 'map', x: 4, y: 0, w: 8, h: 10 },
];

export function DashboardsPage() {
  const { t, i18n } = useTranslation();
  const list = useDashboards(i18n.language);
  return (
    <>
      <h1>{t('dashboard.title')}</h1>
      <p className={page.lead}>{t('dashboard.lead')}</p>
      <Answer query={list}>
        {(answer) => (
          <>
            {answer.may_create && (
              <Link to="/dashboards/new" className={`${page.button} ${css.make}`}>
                {t('dashboard.new')}
              </Link>
            )}
            {GROUPS.map((group) => {
              const items = answer.items.filter((d) => (d.category ?? 'other') === group);
              if (group !== 'situation' && items.length === 0) return null;
              return (
                <section key={group} className={css.group} aria-labelledby={`group-${group}`}>
                  <h2 id={`group-${group}`}>{t(`dashboard.categories.${group}`)}</h2>
                  <ul className={css.cards}>
                    {group === 'situation' && (
                      <>
                        <Card to="/board" title={t('nav.board')} about={t('dashboard.boardAbout')}>
                          <Picture slug="_board" />
                        </Card>
                        <Card to="/situation" title={t('live.title')} about={t('dashboard.situationAbout')}>
                          <Picture slug="_situation" tiles={SITUATION} />
                        </Card>
                      </>
                    )}
                    {items.map((d) => (
                      <Card key={d.slug} to={`/dashboards/${d.slug}`} title={d.title} about={d.about} draft={d.draft}>
                        <Picture slug={d.slug} tiles={d.tiles} />
                      </Card>
                    ))}
                  </ul>
                </section>
              );
            })}
            {answer.items.length === 0 && <p className={page.hint}>{t('dashboard.none')}</p>}
            {/* a card is too small to read a credit on */}
            <p className={css.credits}>
              {t('dashboard.credits')} <Link to="/licences">{t('licences.title')}</Link>
            </p>
          </>
        )}
      </Answer>
    </>
  );
}

function Card({ to, title, about, draft, children }: {
  to: string;
  title: string;
  about?: string | null;
  draft?: boolean;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <li className={css.card}>
      {children}
      <div className={css.text}>
        <h3>
          <Link to={to}>{title}</Link>
          {draft && <span className={css.draft}>{t('dashboard.draft')}</span>}
        </h3>
        {about && <p>{about}</p>}
      </div>
    </li>
  );
}
