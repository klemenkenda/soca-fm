// The portal of an organisation, such as a municipality: its name and emblem, a navigation of its own, and pages that
// show only what lies there, and beside it when the reader asks. For its members and admins; everybody else is told that there is no such page.
import { Suspense, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Route, Routes, useParams } from 'react-router';

import { NavLink, Within } from '../components/Link';
import { ApiError } from '../api/client';
import { useMapBase, type MapBase } from '../api/queries';
import { TabName } from '../components/TabName';
import { Answer, Loading } from '../components/states';
import i18n from '../i18n';
import en from '../i18n/locales/org/en.json';
import sl from '../i18n/locales/org/sl.json';
import { NotFound } from '../pages/NotFound';
import { useOrgAnswer, type OrgAnswer } from './api';
import { alone, OrgContext, type Area, type Box, type Org } from './context';
import css from './org.module.css';
import { ORG_PAGES, type OrgPage } from './pages';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { org: words }, true, false);

/** Pages of the site that a portal neither has nor leads to: their names stand there without a link. */
const CLOSED = ['catalogue', 'catalogue/sources/:name'];

/** The pages of an organisation: those that every one has, and those of its modules that there are, in its order. */
export const pagesOf = (modules: string[]): OrgPage[] => [
  ...ORG_PAGES.filter((p) => !p.module),
  ...modules.flatMap((m) => ORG_PAGES.filter((p) => p.module === m)),
];

/** The answer with the outlines of the neighbours, which the map of the country has. */
export function orgOf(answer: OrgAnswer, base: MapBase): Org {
  const outline = new Map(base.municipalities.map((m) => [m.entity_id, m.geometry as Area['geometry']]));
  return {
    slug: answer.slug,
    name: answer.title,
    emblem: answer.emblem ?? null,
    municipality: { ...answer.municipality, geometry: answer.border },
    neighbours: answer.neighbours.flatMap((n) => {
      const geometry = outline.get(n.entity_id);
      return geometry ? [{ ...n, geometry }] : [];
    }),
    ids: [answer.municipality, ...answer.neighbours].map((a) => a.entity_id),
    box: answer.bbox as Box,
    around: answer.bbox_around as Box,
    dashboards: answer.dashboards,
  };
}

export function OrgPortal() {
  const { slug = '' } = useParams();
  const answer = useOrgAnswer(slug);
  const base = useMapBase();
  if (answer.error instanceof ApiError && answer.error.status === 404) return <NotFound />;
  return <Answer query={answer}>{(a) => <Answer query={base}>{(b) => <Frame answer={a} base={b} />}</Answer>}</Answer>;
}

function Frame({ answer, base }: { answer: OrgAnswer; base: MapBase }) {
  const { t } = useTranslation();
  const org = useMemo(() => orgOf(answer, base), [answer, base]);
  const [wide, setWide] = useState(false); // holds from page to page
  const near = useMemo(() => (wide ? org : alone(org)), [org, wide]);
  const pages = pagesOf(answer.modules);
  const draw = ({ reach, Page }: OrgPage) =>
    reach ? (
      <OrgContext value={near}>
        {org.neighbours.length > 0 && (
          <label className={css.reach}>
            <input type="checkbox" checked={wide} onChange={(e) => setWide(e.target.checked)} />
            {t('org.reach')}
          </label>
        )}
        <Page />
      </OrgContext>
    ) : (
      <Page />
    );
  const root = `/org/${encodeURIComponent(org.slug)}`;
  return (
    <OrgContext value={org}>
      <TabName name={org.name} />
      <div className={css.portal}>
      <header className={css.head}>
        {org.emblem && <img className={css.emblem} src={org.emblem.url} alt={org.emblem.alt} />}
        <div>
          <h1>{org.name}</h1>
          <p>{t('org.for')}</p>
        </div>
      </header>
      <nav className={css.nav} aria-label={t('org.nav.label', { name: org.name })}>
        <ul>
          {pages.map((p) => p.label && (
            <li key={p.path}>
              <NavLink to={p.path ? `${root}/${p.path}` : root} end={p.path === ''}>
                {t(p.label)}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <Within root={root} paths={pages.map((p) => p.path)} closed={CLOSED}>
      <Suspense fallback={<Loading />}>
        <Routes>
          {pages.map((p) => (p.path === '' ? <Route key="first" index element={draw(p)} /> : <Route key={p.path} path={p.path} element={draw(p)} />))}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </Suspense>
      </Within>
      </div>
    </OrgContext>
  ); // prettier-ignore
}
