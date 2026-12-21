// The dashboards the reader may see as cards, each with a picture of itself (`Miniature`), the situation board and the
// dashboard behind it among them, and the way to a new one for those who may make it.
import { lazy, Suspense, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useDashboard, useDashboards, type DashboardSpec } from '../api/queries';
import { Answer } from '../components/states';
import css from '../dashboard/gallery.module.css';
import { Miniature, SCREEN } from '../dashboard/Miniature';
import { BoardPicture } from './Board';
import page from './page.module.css';
import { SituationPage } from './SituationPage';

const Grid = lazy(() => import('../dashboard/Grid').then((m) => ({ default: m.Grid })));

/** Rows of the grid (64 px and a gap of 16) that a picture has room for: what lies below is not fetched. */
const ROWS = Math.ceil(SCREEN.h / 80);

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
              <p>
                <Link to="/dashboards/new">{t('dashboard.new')}</Link>
              </p>
            )}
            <ul className={css.cards}>
              <Card to="/board" title={t('nav.board')} about={t('dashboard.boardAbout')}>
                <BoardPicture />
              </Card>
              <Card to="/situation" title={t('live.title')} about={t('dashboard.situationAbout')}>
                <div className={css.page}>
                  <SituationPage />
                </div>
              </Card>
              {answer.items.map((d) => (
                <Stored key={d.slug} slug={d.slug} title={d.title} />
              ))}
            </ul>
            {answer.items.length === 0 && <p className={page.hint}>{t('dashboard.none')}</p>}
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
      <Miniature>{children}</Miniature>
      <div className={css.text}>
        <h2>
          <Link to={to}>{title}</Link>
          {draft && <span className={css.draft}>{t('dashboard.draft')}</span>}
        </h2>
        {about && <p>{about}</p>}
      </div>
    </li>
  );
}

/** One that is stored as a document. */
function Stored({ slug, title }: { slug: string; title: string }) {
  const { i18n } = useTranslation();
  const lang = i18n.language;
  const spec = useDashboard(slug, lang).data?.spec;
  const about = lang === 'sl' ? spec?.about_sl || spec?.about_en : spec?.about_en || spec?.about_sl;
  return (
    <Card to={`/dashboards/${slug}`} title={title} about={about} draft={!!spec?.draft}>
      {spec && (
        <div className={css.page}>
          <Suspense fallback={null}>
            <Grid
              picture
              spec={top(spec)} filters={{ period: spec.filters.period ?? '7d', quantity: spec.filters.quantity ?? null, hazard: spec.filters.hazard ?? null }} />
          </Suspense>
        </div>
      )}
    </Card>
  );
}

const top = (spec: DashboardSpec): DashboardSpec => ({ ...spec, layout: spec.layout.filter((p) => p.y < ROWS) });
