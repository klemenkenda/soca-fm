// The official warnings of ARSO: before our own alerts wherever those are listed (PLAN.md, O-5), and said to be
// ARSO's. With the board's icons and colours.
import { useTranslation } from 'react-i18next';

import { useEntity } from '../../api/queries';
import { formatTime } from '../../format';
import { Attribution } from '../Attribution';
import { within } from '../board/marks';
import { areaOf, wordsOf, type Official, type OfficialHazard } from '../board/official';
import { OfficialIcon } from '../board/OfficialIcon';
import { Answer } from '../states';
import css from '../overview/overview.module.css';
import own from './OfficialWarnings.module.css';
import { gather, useOfficial } from './useOfficial';

interface Props {
  /** Only those whose area this place lies in; none at a place abroad. */
  at?: { lon?: number | null; lat?: number | null; attrs?: { [key: string]: unknown } };
  /** Only these kinds. */
  hazards?: OfficialHazard[];
}

/** Said to lie in another country. ARSO warns for Slovenia only, but its areas are drawn roughly and reach over the
 * border. A place that names no country keeps its warnings. */
const abroad = (at: Props['at']) => typeof at?.attrs?.country === 'string' && at.attrs.country !== 'SI';

/** Nothing at all when there is none. */
export function OfficialWarnings({ at, hazards }: Props) {
  const { t } = useTranslation();
  const { query, items } = useOfficial();
  if (abroad(at)) return null;
  if (query.isError) return <p className={css.quiet}>{t('official.failed')}</p>;
  const groups = gather(
    items.filter(
      (o) =>
        (!hazards || hazards.includes(o.hazard)) &&
        (!at || (at.lon != null && at.lat != null && within(at.lon, at.lat, o.geometry))),
    ),
  );
  if (groups.length === 0) return null;
  const title = t(at ? 'official.here' : 'official.title');
  return (
    <section className={own.section} aria-label={title}>
      <h3>{title}</h3>
      <ul className={css.alerts}>
        {groups.map((g) => (
          <Warning key={g[0]!.id} of={g} />
        ))}
      </ul>
      <Attribution credits={query.data?.attribution} />
    </section>
  );
}

/** All of them, or those that `keep` keeps, as the content of a widget, which has the title; it says so when there is none. */
export function OfficialList({ keep }: { keep?: (o: Official) => boolean }) {
  const { t } = useTranslation();
  const { query, items, groups: all } = useOfficial();
  const groups = keep ? gather(items.filter(keep)) : all;
  return (
    <Answer query={query}>
      {(page) => (
        <>
          {groups.length === 0 && <p className={css.quiet}>{t('official.none')}</p>}
          <ul className={css.alerts}>
            {groups.map((g) => (
              <Warning key={g[0]!.id} of={g} />
            ))}
          </ul>
          <Attribution credits={page.attribution} />
        </>
      )}
    </Answer>
  );
}

/** Those for the place of a series. The place is asked for only while there are warnings at all. */
export function OfficialWarningsAt({ entity }: { entity: number }) {
  return useOfficial().items.length > 0 ? <AtEntity id={entity} /> : null;
}

function AtEntity({ id }: { id: number }) {
  const place = useEntity(id, useTranslation().i18n.language).data;
  return place ? <OfficialWarnings at={place} /> : null;
}

function Warning({ of }: { of: Official[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const o = of[0]!;
  const words = [wordsOf(o, 'text', lang), wordsOf(o, 'advice', lang)].filter((w) => w.text);
  const web = typeof o.attrs.web === 'string' && /^https?:\/\//i.test(o.attrs.web) ? o.attrs.web : null;
  const kind = t(`arso.kind.${o.hazard}`);
  const when = { from: formatTime(o.start, lang), to: o.end ? formatTime(o.end, lang) : '' };
  return (
    <li>
      <span className={own.icon}>
        <OfficialIcon hazard={o.hazard} severity={o.severity} announced={o.announced} />
      </span>
      <span className={css.alertText}>
        <span>
          <b>{kind.charAt(0).toLocaleUpperCase(lang) + kind.slice(1)}</b>
          {`: ${[...new Set(of.map((x) => areaOf(x, lang)))].join(', ')}`}
        </span>
        <small>
          {t(`arso.severity.${o.severity}`)}, {t(o.announced ? 'official.ahead' : 'official.until', when)}
        </small>
        {(words.length > 0 || web) && (
          <details className={own.more}>
            <summary>{t('official.more')}</summary>
            {words.map((w) => (
              <p key={w.text}>{w.text}</p>
            ))}
            {web && (
              <a href={web} target="_blank" rel="noreferrer noopener">
                {t('official.web')}
              </a>
            )}
          </details>
        )}
      </span>
    </li>
  );
}
