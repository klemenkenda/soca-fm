// The portal of an organisation, such as a municipality: its name and emblem, a menu of its own, and pages that
// show only what lies there, and beside it when the reader asks. For its members and admins; everybody else is told that
// there is no such page.
import { Suspense, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Route, Routes, useLocation, useParams } from 'react-router';

import { Within } from '../components/Link';
import { ApiError } from '../api/client';
import { useMapBase, useMe, type MapBase } from '../api/queries';
import { hasRole, returnPath } from '../auth';
import { SiteName, TabName } from '../components/TabName';
import { Answer, Loading } from '../components/states';
import i18n from '../i18n';
import en from '../i18n/locales/org/en.json';
import sl from '../i18n/locales/org/sl.json';
import { Login } from '../pages/Login';
import { NotFound } from '../pages/NotFound';
import { Frame } from '../shell/Shell';
import { useOrgAnswer, type OrgAnswer } from './api';
import { alone, OrgContext, type Area, type Box, type Org } from './context';
import css from './org.module.css';
import { ORG_PAGES, type OrgPage } from './pages';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { org: words }, true, false);

/** The pages of an organisation: the first, those of its modules that there are, in its order, and those that all have. */
export const pagesOf = (modules: string[]): OrgPage[] => {
  const [first, ...all] = ORG_PAGES.filter((p) => !p.module);
  return [first!, ...modules.flatMap((m) => ORG_PAGES.filter((p) => p.module === m)), ...all];
};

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
    modules: answer.modules,
    dashboards: answer.dashboards,
  };
}

/** Who has not logged in is asked to, on the page itself. It says the same whatever the address, so that nobody learns
 * which portals there are; the portal is asked for only then. */
export function OrgPortal() {
  const { t } = useTranslation();
  const { slug = '' } = useParams();
  const { pathname, search, hash } = useLocation();
  const me = useMe();
  const known = !!me.data && !me.data.anonymous;
  return known ? (
    <Portal slug={slug} />
  ) : (
    <Frame home="/" tagline={t('app.tagline')} items={[]}>
      <TabName name={t('login.title')} />
      <Answer query={me}>{() => <Login back={pathname + search + hash} />}</Answer>
    </Frame>
  );
}

function Portal({ slug }: { slug: string }) {
  const { t } = useTranslation();
  const answer = useOrgAnswer(slug);
  const base = useMapBase();
  if (answer.data && base.data) return <Pages answer={answer.data} base={base.data} />;
  return (
    <Frame home="/" tagline={t('app.tagline')} items={[]}>
      {answer.error instanceof ApiError && answer.error.status === 404 ? <NotFound /> : <Answer query={answer}>{() => <Answer query={base}>{() => null}</Answer>}</Answer>}
    </Frame>
  ); // prettier-ignore
}

function Pages({ answer, base }: { answer: OrgAnswer; base: MapBase }) {
  const { t } = useTranslation();
  const me = useMe();
  const org = useMemo(() => orgOf(answer, base), [answer, base]);
  const [wide, setWide] = useState(false); // holds from page to page
  const near = useMemo(() => (wide ? org : alone(org)), [org, wide]);
  const pages = pagesOf(answer.modules);
  const root = `/org/${encodeURIComponent(org.slug)}`;
  const site = `${t('app.name')} · ${org.name}`;
  const draw = ({ path, label, tab, own, reach, Page }: OrgPage) => {
    const name = label ?? tab;
    return (
      <OrgContext value={reach ? near : org}>
        {name && <TabName name={path === '' ? null : t(name)} />}
        {label && !own && (
          <header className={css.head}>
            {path === '' && org.emblem && <img className={css.emblem} src={org.emblem.url} alt={org.emblem.alt} />}
            <h1>{path === '' ? org.name : t(label)}</h1>
            {reach && org.neighbours.length > 0 && (
              <label className={css.reach}>
                <input type="checkbox" checked={wide} onChange={(e) => setWide(e.target.checked)} />
                {t('org.reach')}
              </label>
            )}
          </header>
        )}
        <Page />
      </OrgContext>
    );
  };
  return (
    <SiteName value={site}>
      {/* `/situation?event=` is the page of one event, which a portal does not have yet: not its board */}
      <Within root={root} paths={pages.map((p) => p.path).filter((p) => p !== 'situation')} closed={['catalogue', 'catalogue/sources/:name']}>
        <Frame
          home={root}
          mark={org.emblem ? <img className={css.mark} src={org.emblem.url} alt="" /> : undefined}
          tagline={org.name}
          barName={site}
          items={pages.flatMap((p) => (p.label ? [{ to: p.path ? `${root}/${p.path}` : root, end: p.path === '', icon: p.icon ?? 'situation', label: t(p.label) }] : []))}
          foot={
            hasRole(me.data, 'operator') && (
              // loaded anew: a link of the application to `/` leads to the first page of the portal
              <a className={css.whole} href={returnPath('/')} title={t('org.whole')}>
                {t('org.whole')}
              </a>
            )
          }
        >
          <div className={css.portal}>
            <Suspense fallback={<Loading />}>
              <Routes>
                {pages.map((p) => (p.path === '' ? <Route key="first" index element={draw(p)} /> : <Route key={p.path} path={p.path} element={draw(p)} />))}
                <Route path="*" element={<NotFound />} />
              </Routes>
            </Suspense>
          </div>
        </Frame>
      </Within>
    </SiteName>
  ); // prettier-ignore
}
