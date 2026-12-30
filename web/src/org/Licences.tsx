// Whose the data of this portal are and on what terms: only of the sources that have something in the municipality or
// beside it, or that its pages draw from. Those that measure there come first, as the API sends them.
import './words';

import { useTranslation } from 'react-i18next';

import { Answer } from '../components/states';
import { ageSeconds, formatAge, formatNumber, formatTime } from '../format';
import { useNow } from '../hooks';
import { CreditCell, LicenceCell } from '../pages/Licences';
import page from '../pages/page.module.css';
import { useOrgSources, type OrgSource } from './api';
import { useOrg } from './context';

/** Names of what is measured before the rest is behind a line. */
const MOST = 6;

function Names({ names }: { names: string[] }) {
  const { t } = useTranslation();
  const rest = names.slice(MOST);
  return (
    <>
      {names.slice(0, MOST).join(', ')}
      {rest.length > 0 && (
        <details>
          <summary>{t('orgSources.more', { count: rest.length })}</summary>
          {rest.join(', ')}
        </details>
      )}
    </>
  );
}

function Row({ s, now }: { s: OrgSource; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const count = (key: string, n: number) => t(`orgSources.${key}`, { count: n, n: formatNumber(n, lang, 0) });
  const there = [
    s.n_places > 0 && count('places', s.n_places),
    s.n_places_around > 0 && count('around', s.n_places_around),
    s.n_events > 0 && count('events', s.n_events),
    s.n_objects > 0 && count('objects', s.n_objects),
  ].filter((x) => x !== false);
  return (
    <tr>
      <td>
        {s.title}
        {s.publisher && <span className={page.sub}>{s.publisher}</span>}
        {s.restricted && <span className={page.sub}>{t('orgSources.restricted', { name: org.name })}</span>}
      </td>
      <td data-head={t('orgSources.what')}>
        <Names names={[...s.measures, ...s.reports]} />
        {s.used_for.length > 0 && <span className={page.sub}>{s.used_for.map((u) => t(`orgSources.use.${u}`)).join(', ')}</span>}
      </td>
      <td data-head={t('orgSources.there')}>
        {there.length > 0 ? there.map((x) => <div key={x}>{x}</div>) : '–'}
        {s.last_ts && (
          <span className={page.sub} title={formatTime(s.last_ts, lang)}>
            {t('orgSources.last', { age: formatAge(ageSeconds(s.last_ts, now), lang) })}
          </span>
        )}
      </td>
      <CreditCell source={s} />
      <LicenceCell source={s} />
    </tr>
  );
}

export function OrgLicences() {
  const { t } = useTranslation();
  const org = useOrg();
  const now = useNow();
  const sources = useOrgSources(org.slug);
  return (
    <>
      <p className={page.lead}>{t('orgSources.lead')}</p>
      <Answer query={sources} isEmpty={(d) => d.items.length === 0}>
        {({ items }) => (
          <div className={page.scroll}>
            <table className={`${page.table} ${page.stacked}`}>
              <thead>
                <tr>
                  <th>{t('licences.source')}</th>
                  <th>{t('orgSources.what')}</th>
                  <th>{t('orgSources.there')}</th>
                  <th>{t('licences.credit')}</th>
                  <th>{t('licences.licence')}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((s) => (
                  <Row key={s.name} s={s} now={now} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Answer>
    </>
  );
}
