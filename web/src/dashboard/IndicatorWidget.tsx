// An indicator: its number, the places behind it as rows with bars, or on the map of the country.
import type { CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../components/Link';
import { useIndicator, useMapBase, type Indicator } from '../api/queries';
import { Attribution } from '../components/Attribution';
import overview from '../components/overview/overview.module.css';
import { SloveniaMap } from '../components/overview/SloveniaMap';
import { Answer } from '../components/states';
import { Value } from '../components/Value';
import { formatAge, formatNumber, formatUnit } from '../format';
import { useNow } from '../hooks';
import css from './dashboard.module.css';
import type { Of } from './spec';

type Item = Indicator['items'][number];

/** The states of a place on the map: as the levels of alerts, and quiet where there is none. */
const COLOUR = { alarm: 'var(--rose)', warning: 'var(--state-warning)', info: 'var(--seq-3)' } as const;
const colourOf = (i: Item) => (i.level ? COLOUR[i.level] : 'var(--seq-2)');

const digits = (unit: string | null | undefined) => (unit === '%' || unit === 'h' ? 1 : 0);
/** `{count}` and `{class}` are no units to read. */
const unitOf = (unit: string | null | undefined) => (unit && !unit.startsWith('{') ? formatUnit(unit) : '');

export function IndicatorBody({ widget: w }: { widget: Of<'indicator'> }) {
  const { i18n } = useTranslation();
  const found = useIndicator(w.code, i18n.language);
  const view = w.view ?? 'both';
  return (
    <Answer query={found}>
      {(x) => (
        <>
          {view === 'map' ? <Places of={x} /> : view !== 'rows' && <Headline of={x} />}
          {(view === 'rows' || view === 'both') && <Rows of={x} top={w.top ?? 10} />}
          <Attribution credits={x.attribution} />
        </>
      )}
    </Answer>
  );
}

function Headline({ of: x }: { of: Indicator }) {
  const { t } = useTranslation();
  return (
    <div className={css.headline} data-level={x.level ?? undefined}>
      <Value
        label={t(`indicator.headline.${x.code}`, { defaultValue: t('dashboard.now') })}
        value={x.value}
        unit={unitOf(x.unit)}
        of={x.unit === '%' ? null : x.of}
        time={x.computed_at}
        maxDigits={digits(x.unit)}
      />
    </div>
  );
}

function Rows({ of: x, top }: { of: Indicator; top: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  if (x.items.length === 0) return x.unit === 'min' || x.unit === 'GB' ? null : <p className={css.quiet}>{t('indicator.none')}</p>;
  const most = Math.max(...x.items.map((i) => i.value ?? 0)) || 1;
  const unit = unitOf(x.unit);
  return (
    <ol className={css.rows} data-bars>
      {x.items.slice(0, top).map((i, n) => (
        <li
          key={n}
          data-level={i.level ?? undefined}
          style={{ '--share': `${100 * Math.min(1, i.share ?? (i.value ?? 0) / most)}%` } as CSSProperties}
        >
          <span>
            {i.series_id != null ? <Link to={`/series/${i.series_id}`}>{i.name}</Link> : i.name}
            {i.detail && <small className={css.detail}> {i.detail}</small>}
          </span>
          <span className={css.number}>
            {i.reading != null
              ? `${formatNumber(i.reading, lang, 1)} ${formatUnit(i.unit)}`
              : i.of != null
                ? t('indicator.of', { n: formatNumber(i.value ?? 0, lang, 0), of: formatNumber(i.of, lang, 0) })
                : `${formatNumber(i.value ?? 0, lang, digits(x.unit))}${unit && ` ${unit}`}`}
          </span>
          <span className={css.age}>{i.ts && formatAge((now - Date.parse(i.ts)) / 1000, lang)}</span>
        </li>
      ))}
    </ol>
  );
}

function Places({ of: x }: { of: Indicator }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const base = useMapBase();
  // the worst is drawn last, over the others
  const placed = x.items.filter((i) => i.lon != null && i.lat != null).reverse();
  const levels = (['alarm', 'warning', 'info'] as const).filter((l) => placed.some((i) => i.level === l));
  return (
    <>
      <SloveniaMap
        base={base.data}
        label={x.title}
        stations={placed.map((i, n) => ({
          key: i.series_id ?? n,
          lon: i.lon!,
          lat: i.lat!,
          colour: colourOf(i),
          href: i.series_id != null ? `/series/${i.series_id}` : undefined,
          tip: (
            <>
              <b>{i.name}</b>
              <span>
                {i.reading != null
                  ? `${formatNumber(i.reading, lang, 1)} ${formatUnit(i.unit)}`
                  : `${formatNumber(i.value ?? 0, lang, 0)} ${unitOf(x.unit)}`}
              </span>
              {i.of != null && <span className={overview.tipDim}>{t('indicator.of', { n: i.value, of: i.of })}</span>}
            </>
          ),
        }))}
      />
      <div className={overview.mapFoot}>
        <ol className={overview.legend} aria-label={t('overview.legend')}>
          {levels.map((l) => (
            <li key={l}>
              <span className={overview.swatch} style={{ background: COLOUR[l] }} aria-hidden="true" />
              {t(`chart.level.${l}`)}: {placed.filter((i) => i.level === l).length}
            </li>
          ))}
          <li>
            <span className={overview.swatch} style={{ background: 'var(--seq-2)' }} aria-hidden="true" />
            {t('indicator.quiet')}: {placed.filter((i) => !i.level).length}
          </li>
        </ol>
      </div>
    </>
  );
}
