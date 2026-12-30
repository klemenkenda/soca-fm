// The gauges above those of the municipality: high water comes from there. How long it usually takes is counted from
// past waves; it is no warning time, and the times of two stretches are not added up.
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../api/client';
import { Attribution } from '../components/Attribution';
import { Link } from '../components/Link';
import { ageSeconds, formatAge, formatNumber, formatUnit } from '../format';
import { useNow } from '../hooks';
import { placeName } from '../placeName';
import { useTravelTimes } from './area/data';
import { useOrg } from './context';
import css from './org.module.css';

/** A value older than this is not "now". */
const OLD_S = 6 * 3600;

/** `ours`: the gauges listed as the municipality's own, which are not told again. Nothing at all where none is above. */
export function Upstream({ ours }: { ours: ReadonlySet<number> }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const now = useNow();
  const query = useTravelTimes(org);
  if (query.isError) return <p className={css.quiet}>{t('org.upstream.failed')}</p>;
  const pairs = (query.data?.items ?? []).filter((p) => !ours.has(p.from_gauge.entity_id));
  if (pairs.length === 0) return null;
  const takes = (p: Schemas['TravelTime']) => {
    const to = placeName(p.to_gauge.name, t);
    if (p.hours) return t('org.upstream.hours', { to, n: formatNumber(p.hours.median, lang, 1) });
    if (p.below_hours != null) return t('org.upstream.below', { to });
    return t('org.upstream.unknown', { to });
  };
  return (
    <section aria-label={t('org.upstream.title')}>
      <h3>{t('org.upstream.title')}</h3>
      <ul className={css.places}>
        {pairs.map((p) => {
          const ages = p.from_gauge.newest.map((v) => formatAge(ageSeconds(v.ts, now), lang));
          const together = ages.length > 1 && ages.every((a) => a === ages[0]); // their time is said once
          return (
          <li key={`${p.from_gauge.entity_id}-${p.to_gauge.entity_id}`}>
            <span>
              <Link to={`/entities/${p.from_gauge.entity_id}`}>{placeName(p.from_gauge.name, t)}</Link> <small>{takes(p)}</small>
            </span>
            <span className={css.values}>
              {p.from_gauge.newest.map((v) => {
                const age = ageSeconds(v.ts, now);
                return (
                  <Link key={v.series_id} to={`/series/${v.series_id}`} data-old={age > OLD_S || undefined}>
                    <small>{t(`org.quantity.${v.quantity}`)}</small> <b>{`${formatNumber(v.value, lang, Math.abs(v.value) < 10 ? 2 : 0)} ${formatUnit(v.unit)}`.trim()}</b>{' '}
                    {!together && <small>{formatAge(age, lang)}</small>}
                  </Link>
                );
              })}
              {together && <small>{ages[0]}</small>}
            </span>
          </li>
          );
        })}
      </ul>
      <p className={css.quiet}>{t('org.upstream.note')}</p>
      <Attribution credits={query.data?.attribution} />
    </section>
  ); // prettier-ignore
}
