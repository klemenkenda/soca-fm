// The store behind the API, at the top of the overview: how much there is, how much of it the reader sees, and
// what the last day brought. The two numbers that grow all the time show their last days as bars.
import type { CSSProperties, ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useGrowth, useMe, useReady, useSources } from '../../api/queries';
import { ageSeconds, formatAge, formatCount, formatNumber, formatTime } from '../../format';
import { useNow } from '../../hooks';
import { Answer } from '../states';
import css from './StoreStrip.module.css';

/** The loader normally follows the files within a minute; five minutes behind is worth a mark. */
const LOADER_STALE_S = 300;

const ICONS = {
  values: 'M3 17l5-6 4 3 8-9M15 5h5v5',
  events: 'M13 2.5 5 13.5h6l-1 8 8-11h-6Z',
  series: 'M3 7c3-4 6 4 9 0s6 4 9 0M3 13c3-4 6 4 9 0s6 4 9 0M3 19c3-4 6 4 9 0s6 4 9 0',
  sources: 'M12 12V21M12 12 5 6M12 12l7-6M5 6a2 2 0 1 0-.1 0M19 6a2 2 0 1 0-.1 0M12 14a2 2 0 1 0-.1-4 2 2 0 0 0 .1 4Z',
  buildings: 'M4 21V8l7-4v17M11 21V10h9v11M2.5 21h19M7 11v.1M7 15v.1M15 14h1.500M15 17.500h1.5',
  places: 'M12 21s-6.5-5.8-6.5-11a6.5 6.5 0 0 1 13 0c0 5.2-6.5 11-6.5 11ZM12 12.300a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.600Z',
  road_sections: 'M7 21 10 3M17 21 14 3M12 5v2.500M12 11v2.500M12 17v2.5',
} as const;

const Glyph = ({ of }: { of: keyof typeof ICONS }) => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d={ICONS[of]} />
  </svg>
);

/** What the store holds that stands in registers and does not grow by the day (D-126). */
const STANDING = [
  ['buildings', 'situation.buildings'],
  ['places', 'situation.places'],
  ['road_sections', 'situation.roadSections'],
] as const;

function Tile({ icon, tone, label, value, of, children }: {
  icon: keyof typeof ICONS;
  tone: string;
  label: string;
  value: number;
  /** all there is, where the reader sees only a part */
  of?: number | null;
  children?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const exact = (n: number) => formatNumber(n, i18n.language, 0);
  const part = of != null && of > value;
  return (
    <div className={css.tile} style={{ '--tone': tone } as CSSProperties}>
      <span className={css.name}>
        <span className={css.badge}>
          <Glyph of={icon} />
        </span>
        {label}
      </span>
      <span className={css.number} title={`${exact(value)}${part ? ` / ${exact(of)}` : ''}`}>
        {formatCount(value, i18n.language)}
        {part && <span className={css.of}>{t('value.of', { total: formatCount(of, i18n.language) })}</span>}
      </span>
      {children && <span className={css.foot}>{children}</span>}
    </div>
  );
}

/** The last 24 hours against the 24 before them, and the days before as bars. */
function LastDays({ days, what }: { days: number[] | undefined; what: string }) {
  const { t, i18n } = useTranslation();
  if (!days || days.length < 2) return null;
  const [before, last] = days.slice(-2) as [number, number];
  const change = before > 0 ? Math.round((100 * (last - before)) / before) : null;
  const top = Math.max(1, ...days);
  return (
    <>
      <span>
        <b>{t(what, { n: formatCount(last, i18n.language) })}</b>
        {change != null && (
          <span data-way={change > 0 ? 'up' : change < 0 ? 'down' : undefined}>
            {change === 0
              ? t('situation.asBefore')
              : t(change > 0 ? 'situation.more' : 'situation.fewer', {
                  share: formatNumber(Math.abs(change), i18n.language, 0),
                })}
          </span>
        )}
      </span>
      <span className={css.days} role="img" aria-label={t('situation.days', { list: days.map((n) => formatCount(n, i18n.language)).join(', ') })}>
        {days.map((n, i) => (
          <span key={i} style={{ height: `${(100 * n) / top}%` }} title={formatNumber(n, i18n.language, 0)} />
        ))}
      </span>
    </>
  );
}

function Share({ value, of }: { value: number; of: number | undefined }) {
  const { t, i18n } = useTranslation();
  if (!of || of <= value) return null;
  const share = (100 * value) / of;
  return (
    <>
      <span>{t('situation.yours', { share: formatNumber(share, i18n.language, 0) })}</span>
      <span className={css.share} aria-hidden="true">
        <span style={{ width: `${share}%` }} />
      </span>
    </>
  );
}

function Newest() {
  const { t, i18n } = useTranslation();
  const ready = useReady();
  const now = useNow();
  if (ready.isError) return <span className={css.live} data-stale>{t('situation.notReady')}</span>;
  if (!ready.data?.last_loaded) return null;
  const at = ready.data.last_loaded;
  // the lag is the server's; the clock of the browser only carries it on
  const lag = Math.max(ready.data.loader_lag_s ?? 0, 0) + Math.max(0, (now - ready.dataUpdatedAt) / 1000);
  return (
    <span className={css.live} data-stale={lag > LOADER_STALE_S || undefined}>
      <i aria-hidden="true" />
      <time dateTime={at} title={formatTime(at, i18n.language)}>
        {t('situation.newest', { age: formatAge(Number.isFinite(lag) ? lag : ageSeconds(at, now), i18n.language) })}
      </time>
    </span>
  );
}

export function StoreStrip() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const sources = useSources(lang);
  const growth = useGrowth();
  const me = useMe();
  return (
    <section className={css.strip} aria-label={t('situation.store')}>
      <div className={css.top}>
        <h2>{t('situation.store')}</h2>
        <Newest />
      </div>
      <Answer query={sources} isEmpty={(data) => data.items.length === 0}>
        {(data) => {
          const series = data.items.reduce((sum, source) => sum + source.n_series, 0);
          const values = data.items.reduce((sum, source) => sum + source.n_obs, 0);
          const total = data.total;
          const partial =
            total != null &&
            (total.sources > data.items.length || total.series > series || total.observations > values);
          return (
            <>
              <div className={css.tiles}>
                <Tile icon="values" tone="var(--cat-1)" label={t('situation.values')} value={values} of={total?.observations}>
                  <LastDays days={growth.data?.observations} what="situation.day" />
                </Tile>
                {!!total?.events && (
                  <Tile icon="events" tone="var(--cat-2)" label={t('situation.events')} value={total.events}>
                    <LastDays days={growth.data?.events} what="situation.day" />
                  </Tile>
                )}
                <Tile icon="series" tone="var(--accent)" label={t('situation.series')} value={series} of={total?.series}>
                  <Share value={series} of={total?.series} />
                </Tile>
                <Tile icon="sources" tone="var(--cat-7)" label={t('situation.sources')} value={data.items.length} of={total?.sources}>
                  <Share value={data.items.length} of={total?.sources} />
                </Tile>
              </div>
              <ul className={css.rest}>
                {STANDING.map(
                  ([key, label]) =>
                    !!total?.[key] && (
                      <li key={key} className={css.small} title={formatNumber(total[key], lang, 0)}>
                        <Glyph of={key} />
                        <b>{formatCount(total[key], lang)}</b> {t(label)}
                      </li>
                    ),
                )}
              </ul>
              {partial && (
                <p className={css.note}>
                  {me.data && !me.data.anonymous ? t('situation.partRole') : t('situation.partPublic')}
                </p>
              )}
            </>
          );
        }}
      </Answer>
    </section>
  );
}
