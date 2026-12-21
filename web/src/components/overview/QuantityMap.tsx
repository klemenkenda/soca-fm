// One quantity on the map of the country: every station by its newest value, with the legend, the
// same values as a table, and whose they are. The overview and the dashboards draw it.
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useLatest, useMapBase, useQuantities, type LatestItem } from '../../api/queries';
import { formatAge, formatNumber, formatUnit, plainCode } from '../../format';
import { Attribution } from '../Attribution';
import { barTop, diverging, even, plausible, sequential, type Classes } from './geo';
import css from './overview.module.css';
import { BAR_MAX, SloveniaMap, type Station } from './SloveniaMap';

/** How each layer's values are shown: cold and warm around 0 °C, even steps, quantiles, or bars of the amount. */
const DIVERGING = new Set(['air_temperature']);
const EVEN = new Set(['water_temperature']);
/** Values that gather around a typical one, so a value far from it is a broken sensor. */
const NEAR = new Set(['air_temperature', 'water_temperature']);
const BARS: Record<string, string> = { snow_depth: 'var(--seq-3)', precipitation: 'var(--seq-5)' };
/** A station's value older than this is not on the map: it would not be "now". */
const FRESH_S = 26 * 3600;

function Legend({ classes, unit, digits }: { classes: Classes; unit: string; digits: number }) {
  const { t, i18n } = useTranslation();
  const n = (v: number) => formatNumber(v, i18n.language, digits);
  const e = classes.edges;
  return (
    <ol className={css.legend} aria-label={t('overview.legend')}>
      {classes.colours.map((colour, i) => (
        <li key={i}>
          <span className={css.swatch} style={{ background: colour }} aria-hidden="true" />
          {e.length === 0
            ? t('overview.all')
            : i === 0
              ? t('overview.below', { v: n(e[0]!) })
              : i === e.length
                ? t('overview.from', { v: n(e[i - 1]!) })
                : `${n(e[i - 1]!)} – ${n(e[i]!)}`}
        </li>
      ))}
      {unit && <li className={css.legendUnit}>{unit}</li>}
    </ol>
  );
}

export type Placed = LatestItem & { lon: number; lat: number; value: number };

/** The newest values that are of now, and apart from them those no weather explains (a broken sensor). */
export function useNewest(layer: string) {
  const { i18n } = useTranslation();
  const quantities = useQuantities(i18n.language);
  const latest = useLatest(layer);
  const recentOnes = useMemo(
    () =>
      (latest.data?.items ?? []).filter(
        (s): s is LatestItem & { lon: number; lat: number; value: number } =>
          s.lon != null && s.lat != null && s.value != null && s.age_s <= FRESH_S,
      ),
    [latest.data],
  );
  // a broken sensor (a citizen thermometer at -110 °C) is left off the map and counted, so the scale shows the weather
  const quantity = quantities.data?.get(layer);
  const [fresh, implausible] = useMemo(() => {
    const ok = plausible(
      recentOnes.map((s) => s.value),
      quantity?.valid_min,
      quantity?.valid_max,
      NEAR.has(layer),
    );
    return [recentOnes.filter((s) => ok(s.value)), recentOnes.filter((s) => !ok(s.value))];
  }, [recentOnes, quantity, layer]);
  return { latest, fresh, implausible, name: quantity?.name ?? plainCode(layer) };
}

export function QuantityMap({ quantity: layer }: { quantity: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const base = useMapBase();
  const { latest, fresh, implausible, name } = useNewest(layer);
  const classes = useMemo(() => {
    const values = fresh.map((s) => s.value);
    return DIVERGING.has(layer) ? diverging(values) : EVEN.has(layer) ? even(values) : sequential(values);
  }, [fresh, layer]);
  const unit = formatUnit(fresh[0]?.unit);
  const digits = 1;
  // snow and rain are amounts: a bar per station, as tall as the amount on one scale for all
  const barColour = BARS[layer];
  const top = barColour ? barTop(fresh.map((s) => s.value)) : 1;
  const stations: Station[] = fresh.map((s) => ({
    key: s.series_id,
    lon: s.lon,
    lat: s.lat,
    colour: barColour ?? classes.colours[classes.classOf(s.value)]!,
    bar: barColour ? s.value / top : undefined,
    href: `/series/${s.series_id}`,
    tip: (
      <>
        <b>{s.name}</b>
        <span>
          {formatNumber(s.value, lang, digits)} {unit}
        </span>
        <span className={css.tipDim}>{formatAge(s.age_s, lang)}</span>
      </>
    ),
  }));

  return (
    <>
      <SloveniaMap base={base.data} stations={stations} label={t('overview.mapLabel', { layer: name })} />
      <div className={css.mapFoot}>
        {fresh.length > 0 &&
          (barColour ? (
            <ol className={css.barLegend} aria-label={t('overview.legend')}>
              {[top / 4, top / 2, top].map((v) => (
                <li key={v}>
                  <span style={{ height: 3 + (BAR_MAX * (v / top)) / 3, background: barColour }} aria-hidden="true" />
                  {formatNumber(v, lang, 1)} {unit}
                </li>
              ))}
              <li className={css.legendUnit}>{t('overview.barHint')}</li>
            </ol>
          ) : (
            <Legend classes={classes} unit={unit} digits={digits} />
          ))}
        <span className={css.count}>
          {latest.isPending
            ? t('state.loading')
            : t('overview.stations', { count: fresh.length, n: formatNumber(fresh.length, lang) })}
          {implausible.length > 0 && (
            <>
              {', '}
              <span
                title={implausible.map((s) => `${s.name}: ${formatNumber(s.value, lang, digits)} ${unit}`).join('\n')}
              >
                {t('overview.implausible', {
                  count: implausible.length,
                  n: formatNumber(implausible.length, lang),
                })}
              </span>
            </>
          )}
        </span>
      </div>
      {fresh.length > 0 && (
        <details className={css.table}>
          <summary>{t('overview.asTable')}</summary>
          <table>
            <thead>
              <tr>
                <th>{t('overview.station')}</th>
                <th className={css.num}>{name}</th>
                <th>{t('overview.measured')}</th>
              </tr>
            </thead>
            <tbody>
              {[...fresh]
                .sort((a, b) => b.value - a.value)
                .map((s) => (
                  <tr key={s.series_id}>
                    <td>
                      <Link to={`/series/${s.series_id}`}>{s.name}</Link>
                    </td>
                    <td className={css.num}>
                      {formatNumber(s.value, lang, digits)} {unit}
                    </td>
                    <td>{formatAge(s.age_s, lang)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </details>
      )}
      {<Attribution credits={latest.data?.attribution} />}
    </>
  );
}
