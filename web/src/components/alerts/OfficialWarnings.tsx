// The official warnings of ARSO: before our own alerts wherever those are listed (PLAN.md, O-5), and said to be ARSO's.
import { useTranslation } from 'react-i18next';

import { formatTime } from '../../format';
import { Attribution } from '../Attribution';
import css from '../overview/overview.module.css';
import { useEventNames } from '../overview/eventNames';
import { AlertIcon } from './AlertIcon';
import type { Glyph } from './kinds';
import own from './OfficialWarnings.module.css';
import { useOfficial, type Official } from './useOfficial';

const GLYPH: Record<string, Glyph> = {
  warning_flood: 'water',
  warning_rain: 'water',
  warning_coast: 'water',
  warning_wind: 'air',
  warning_heat: 'temperature',
  warning_cold: 'temperature',
};
const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v.trim() : null);

/** Nothing at all when there is none. */
export function OfficialWarnings() {
  const { t, i18n } = useTranslation();
  const { query, items } = useOfficial();
  const { nameOf } = useEventNames(i18n.language);
  if (query.isError) return <p className={css.quiet}>{t('official.failed')}</p>;
  if (items.length === 0) return null;
  return (
    <section className={own.section} aria-label={t('official.title')}>
      <h3>{t('official.title')}</h3>
      <ul className={css.alerts}>
        {items.map((w) => (
          <Warning key={w.id} of={w} name={nameOf(w.type)} />
        ))}
      </ul>
      <Attribution credits={query.data?.attribution} />
    </section>
  );
}

function Warning({ of: w, name }: { of: Official; name: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const first = w.events[0]!.attrs;
  // the waters service writes in English only
  const said = (key: string) => text(first[`${key}_${lang}`]) ?? text(first[`${key}_en`]) ?? text(first[`${key}_sl`]);
  const areas = [
    ...new Set(w.events.map((e) => text(e.attrs[lang === 'sl' ? 'area' : 'area_en']) ?? text(e.attrs.area))),
  ].filter((a): a is string => a != null);
  const words = [said('text'), said('advice')].filter((x): x is string => x != null);
  const web = text(first.web);
  return (
    <li>
      <AlertIcon shape="hazard" glyph={GLYPH[w.type] ?? 'other'} level={w.severity >= 3 ? 'alarm' : 'warning'} />
      <span className={css.alertText}>
        <span>
          <b>{name}</b>
          {areas.length > 0 && `: ${areas.join(', ')}`}
        </span>
        <small>
          <span className={own.colour} data-severity={Math.min(w.severity, 3)}>
            {t(`official.severity.${Math.min(w.severity, 3)}`)}
          </span>
          {', '}
          {t(w.ahead ? 'official.ahead' : 'official.until', {
            from: formatTime(w.start, lang),
            to: formatTime(w.end, lang),
          })}
        </small>
        {(words.length > 0 || web) && (
          <details className={own.more}>
            <summary>{t('official.more')}</summary>
            {words.map((x) => (
              <p key={x}>{x}</p>
            ))}
            {web && /^https?:\/\//i.test(web) && (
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
