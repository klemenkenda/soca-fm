// Where the data of the situation's details come from (D-090): who made them, what they mean, of what day they are and
// on what terms they may be used. For a danger area that is a map, the buildings and the residents counted on it.
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useExposure, useSources } from '../../api/queries';
import { formatDay, formatInstant, plainCode } from '../../format';
import { START } from '../exposure/choice';
import { Failed, Loading } from '../states';
import type { Risk } from './marks';
import css from './situation.module.css';

interface Maker {
  publisher?: string | null;
  landing_url?: string | null;
  licence?: string | null;
  licence_url?: string | null;
}

/** Only web addresses become links: the text comes from data. */
function Out({ href, children }: { href?: string | null; children: ReactNode }) {
  return href && /^https?:\/\//i.test(href) ? (
    <a href={href} target="_blank" rel="noreferrer noopener">
      {children}
    </a>
  ) : (
    <>{children}</>
  );
}

/** The licence by its name when it opens with one; the registry adds sentences of explanation to it. */
export const licenceName = (licence: string) => /^CC[ -]BY(-[A-Z]{2})*( \d\.\d)?/.exec(licence)?.[0] ?? null;

/** One origin: what it is, how it was used here, and by whom, of when and on what terms. */
function Origin({ title, how, maker, dates }: { title: string; how: string; maker: Maker; dates: string[] }) {
  const { t } = useTranslation();
  const licence = maker.licence && (licenceName(maker.licence) ?? (maker.licence_url ? t('provenance.terms') : maker.licence));
  return (
    <li>
      <b>{title}</b>
      <p>{how}</p>
      <p className={css.quiet}>
        {maker.publisher && <Out href={maker.landing_url}>{maker.publisher}</Out>}
        {dates.map((d) => ` · ${d}`)}
        {licence && ' · '}
        {licence && <Out href={maker.licence_url}>{licence}</Out>}
      </p>
    </li>
  );
}

/** Of one source of the registry: a warning's measurements, an event's report. */
export function SourceProvenance({ source, also = [], title, how, dates = [], children }: {
  source: string | undefined;
  /** more sources of the same data */
  also?: string[];
  title: string;
  how: string;
  dates?: string[];
  /** origins beside it */
  children?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const sources = useSources(i18n.language);
  const makerOf = (name: string) => sources.data?.items.find((s) => s.name === name) ?? { publisher: plainCode(name) };
  return (
    <div className={css.provenance}>
      <h3>{t('provenance.title')}</h3>
      {sources.isPending ? (
        <Loading />
      ) : sources.isError ? (
        <Failed onRetry={() => void sources.refetch()} />
      ) : (
        <ul>
          {source && [source, ...also].map((name) => <Origin key={name} title={title} how={how} maker={makerOf(name)} dates={dates} />)}
          {children}
        </ul>
      )}
    </div>
  );
}

/** What SOCA-DT itself made of the data: a rule or a forecast. No publisher but us. */
export function OwnOrigin({ title, how }: { title: string; how: string }) {
  return (
    <li>
      <b>{title}</b>
      <p>{how}</p>
    </li>
  );
}

/** Of the numbers in danger areas: each hazard's map, then the buildings and residents that all of them count. */
export function RiskProvenance({ hazards, open }: { hazards: Risk[]; open: boolean }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const answers = {
    flood: useExposure('flood', START.flood, 'municipality'),
    landslide: useExposure('landslide', START.landslide, 'municipality'),
    wildfire: useExposure('wildfire', START.wildfire, 'municipality'),
  };
  const originsOf = (r: Risk) => answers[r].data?.origins ?? [];
  const shared = hazards.map(originsOf).find((o) => o.length) ?? [];
  const shown = [
    ...hazards.flatMap((r) => originsOf(r).filter((o) => o.part === 'map').map((o) => ({ key: r as string, o }))),
    ...shared.filter((o) => o.part !== 'map').map((o) => ({ key: o.part as string, o })),
  ];
  const counted = hazards.map((r) => answers[r].data?.refreshed_at).find(Boolean);
  if (!shown.length) return null;
  return (
    <details className={css.provenance} open={open}>
      <summary>{t('provenance.title')}</summary>
      <ul>
        {shown.map(({ key, o }) => (
          <Origin
            key={key}
            title={t(`provenance.of.${key}.title`)}
            how={t(`provenance.of.${key}.how`)}
            maker={o}
            dates={
              o.file_date
                ? [t(o.file_date_is === 'fetched' ? 'provenance.fetched' : 'provenance.file', { day: formatDay(o.file_date, lang) })]
                : []
            }
          />
        ))}
      </ul>
      {counted && <p className={css.quiet}>{t('provenance.counted', { time: formatInstant(counted, lang) })}</p>}
    </details>
  );
}
