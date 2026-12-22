// Groundwater of the next seven days: where it rises and where it falls. The level is measured from the surface down
// (negative below it); here it is said as the depth to the water, and a change as a rise or a fall of the water.
import { useTranslation } from 'react-i18next';

import { useMapBase, type ForecastSeriesItem } from '../../api/queries';
import { formatNumber, formatTime, formatUnit } from '../../format';
import page from '../../pages/page.module.css';
import overview from '../overview/overview.module.css';
import { SloveniaMap, type Station } from '../overview/SloveniaMap';
import status from '../status/status.module.css';
import css from './wells.module.css';

export type Order = 'place' | 'rise' | 'fall';

export const DEPTH = 'groundwater_level_rel_surface';
export const isDepth = (s: ForecastSeriesItem) => s.quantity === DEPTH;

/** How much higher the water is expected at the end of the forecast than at the newest reading; below 0: lower. */
export const change = (s: ForecastSeriesItem) => (s.last == null || s.measured == null ? null : s.last - s.measured);

export function inOrder(wells: ForecastSeriesItem[], order: Exclude<Order, 'place'>): ForecastSeriesItem[] {
  const sign = order === 'rise' ? -1 : 1;
  // those without a change stay at the end either way
  const by = (s: ForecastSeriesItem) => (change(s) == null ? Infinity : sign * change(s)!);
  return [...wells].sort((a, b) => (by(a) < by(b) ? -1 : by(a) > by(b) ? 1 : 0));
}

/** The last day a forecast speaks of, "27 Dec": its mean is labelled by the end of the day, in UTC. */
export function lastDay(last_at: string | null | undefined, lang: string): string {
  if (!last_at) return '';
  const locale = lang === 'sl' ? 'sl-SI' : 'en-GB';
  return new Date(Date.parse(last_at) - 43_200_000).toLocaleDateString(locale, { day: 'numeric', month: 'short', timeZone: 'UTC' });
}

/** Steps of the change in cm: what is within the first one either way counts as no change. */
const STEADY = 5;
const MUCH = 20;
const CLASSES = ['fallMuch', 'fall', 'steady', 'rise', 'riseMuch'] as const;
type Class = (typeof CLASSES)[number];
const COLOUR: Record<Class, string> = {
  fallMuch: 'var(--heat-5)',
  fall: 'var(--heat-3)',
  steady: 'var(--dim)',
  rise: 'var(--seq-3)',
  riseMuch: 'var(--seq-6)',
};

export function classOf(cm: number): Class {
  if (Math.abs(cm) < STEADY) return 'steady';
  if (cm < 0) return cm <= -MUCH ? 'fallMuch' : 'fall';
  return cm >= MUCH ? 'riseMuch' : 'rise';
}

/** "287 cm" down to the water; one that stands above the surface says so. */
function useDepth() {
  const { t, i18n } = useTranslation();
  return (level: number | null | undefined, unit: string | null | undefined) => {
    if (level == null) return '–';
    const size = `${formatNumber(Math.abs(level), i18n.language, 0)} ${formatUnit(unit)}`;
    return level > 0 ? t('wells.above', { value: size }) : size;
  };
}

function Change({ well }: { well: ForecastSeriesItem }) {
  const { t, i18n } = useTranslation();
  const cm = change(well);
  if (cm == null) return <>–</>;
  const n = Math.round(cm);
  if (n === 0) return <>{t('wells.same')}</>;
  return (
    <span className={css.change} data-way={n > 0 ? 'up' : 'down'}>
      <span aria-hidden="true">{n > 0 ? '▲' : '▼'}</span>
      {t(n > 0 ? 'wells.higher' : 'wells.lower', {
        value: `${formatNumber(Math.abs(n), i18n.language, 0)} ${formatUnit(well.unit)}`,
      })}
    </span>
  );
}

/** In the row of a well: the depth to the water now and at the end of the forecast, and what that means. */
export function DepthPairs({ well }: { well: ForecastSeriesItem }) {
  const { t, i18n } = useTranslation();
  const depth = useDepth();
  return (
    <dl className={status.pairs}>
      <dt>{t('wells.now')}</dt>
      <dd title={well.measured_at ? formatTime(well.measured_at, i18n.language) : undefined}>
        {depth(well.measured, well.unit)}
      </dd>
      <dt>{well.last_at ? lastDay(well.last_at, i18n.language) : t('wells.expected')}</dt>
      <dd>{depth(well.last, well.unit)}</dd>
      <dt>{t('wells.water')}</dt>
      <dd>
        <Change well={well} />
      </dd>
    </dl>
  );
}

export function Wells({ wells }: { wells: ForecastSeriesItem[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const base = useMapBase();
  const depth = useDepth();
  const known = wells.filter((w) => change(w) != null);
  const count = (...classes: Class[]) => known.filter((w) => classes.includes(classOf(change(w)!))).length;
  const stations: Station[] = known
    .filter((w) => w.lon != null && w.lat != null)
    .map((w) => ({
      key: w.series_id,
      lon: w.lon!,
      lat: w.lat!,
      colour: COLOUR[classOf(change(w)!)],
      href: `/series/${w.series_id}`,
      tip: (
        <>
          <b>{w.place}</b>
          <span>
            <Change well={w} />
          </span>
          <span className={overview.tipDim}>
            {depth(w.measured, w.unit)} → {depth(w.last, w.unit)}
          </span>
        </>
      ),
    }));
  if (known.length === 0) return null;
  return (
    <section className={page.section} aria-label={t('wells.title')}>
      <h2>{t('wells.title')}</h2>
      <div className={css.wells}>
        <div className={css.map}>
          <SloveniaMap base={base.data} stations={stations} label={t('wells.mapLabel')} dot={11} />
        </div>
        <div>
          <p className={css.counts}>
            {t('wells.counts', {
              rise: formatNumber(count('rise', 'riseMuch'), lang),
              fall: formatNumber(count('fall', 'fallMuch'), lang),
              steady: formatNumber(count('steady'), lang),
              cm: STEADY,
              day: lastDay(known.map((w) => w.last_at ?? '').sort().at(-1), lang),
            })}
          </p>
          <ol className={css.legend} aria-label={t('overview.legend')}>
            {[...CLASSES].reverse().map((c) => (
              <li key={c}>
                <span className={overview.swatch} style={{ background: COLOUR[c] }} aria-hidden="true" />
                {t(`wells.classes.${c}`, { small: STEADY, large: MUCH })}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
}
