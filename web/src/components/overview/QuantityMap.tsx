// One quantity on the map of the country: every station by its newest value, with the legend, the
// same values as a table, and whose they are. The overview and the dashboards draw it.
import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../Link';
import { useLatest, useMapBase, useQuantities, type LatestItem } from '../../api/queries';
import { formatAge, formatNumber, formatShown, formatUnit, formatValue, plainCode, shownUnit, shownValue } from '../../format';
import { Attribution } from '../Attribution';
import { impossible, LeftOut } from '../possible';
import { barTop, diverging, inBox, inside, plausible, sequential, WIND, type Classes } from './geo';
import css from './overview.module.css';
import { BAR_MAX, SloveniaMap, type Station } from './SloveniaMap';
import { placeName } from '../../placeName';

/** How each layer's values are shown: degrees in their fixed colours, quantiles in one hue, or bars of the amount. */
const DEGREES = new Set(['air_temperature', 'water_temperature']);
/** Values that gather around a typical one, so a value far from it is a broken sensor. */
const NEAR = new Set(['air_temperature', 'water_temperature']);
const BARS: Record<string, string> = { snow_depth: 'var(--snow)', precipitation: 'var(--cat-1)' };
/** A station's value older than this is not on the map: it would not be "now". */
const FRESH_S = 26 * 3600;

function Legend({ classes, unit, digits }: { classes: Classes; unit: string | null | undefined; digits: number }) {
  const { t, i18n } = useTranslation();
  const n = (v: number) => formatShown(v, unit, i18n.language, digits);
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
      {formatUnit(unit) && <li className={css.legendUnit}>{formatUnit(unit)}</li>}
    </ol>
  );
}

export type Placed = LatestItem & { lon: number; lat: number; value: number };

/** Of which fuel a price is; empty where the quantity says it all. */
export const ownName = (s: Pick<LatestItem, 'series_name' | 'series_name_sl'>, lang: string): string =>
  (lang === 'sl' && s.series_name_sl) || s.series_name || '';

/** Whether a place is in another country: on the map as a neighbour, but in no ranking of Slovenia. */
export const abroad = (s: Pick<LatestItem, 'country'>) => s.country != null && s.country !== 'SI';

/** In the unit in which it is shown: the road stations send the wind in km/h, all others in m/s. */
const asShown = (s: Placed): Placed => ({ ...s, value: shownValue(s.value, s.unit), unit: shownUnit(s.unit) });

/** The newest values that are of now, each in the unit in which it is shown, and apart from them those no weather explains (a broken sensor). */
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
    // the range of the quantity holds in its own unit; what is far from all others is judged among the rest
    const outside = (s: Placed) => impossible(s.value, s.unit, quantity);
    const values = recentOnes.filter((s) => !outside(s)).map((s) => s.value);
    const near = plausible(values, null, null, NEAR.has(layer));
    const nearEnough = plausible(values, null, null, NEAR.has(layer), 2); // for the stations of a weather service
    const ok = (s: Placed) => !outside(s) && (s.official || abroad(s) ? nearEnough : near)(s.value);
    return [recentOnes.filter(ok).map(asShown), recentOnes.filter((s) => !ok(s)).map(asShown)];
  }, [recentOnes, quantity, layer]);
  return { latest, fresh, implausible, name: quantity?.name ?? plainCode(layer) };
}

/** A neighbour's station farther than this from the border says nothing about Slovenia. One of the bands of the map. */
const BORDER_KM = 10;

/** `above`: marks that lie on top of the stations, as open alerts. */
export function QuantityMap({ quantity: layer, above = [] }: { quantity: string; above?: Station[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const base = useMapBase();
  const { latest, fresh: everywhere, implausible: wrong, name } = useNewest(layer);
  // only the country and a strip along its border
  const strip = base.data?.bands?.find((b) => b.km === BORDER_KM)?.geometry;
  const shown = useCallback(
    (s: Placed) => inBox(s.lon, s.lat) && (strip ? inside(strip, s.lon, s.lat) : !abroad(s)),
    [strip],
  );
  const fresh = useMemo(() => everywhere.filter(shown), [everywhere, shown]);
  const implausible = wrong.filter(shown);
  // the neighbours are dots only: the count, the scale and the ranking are of Slovenia, unless it has no station at all
  const ours = useMemo(() => {
    const home = fresh.filter((s) => !abroad(s));
    return home.length > 0 ? home : fresh;
  }, [fresh]);
  const classes = useMemo(() => {
    const values = ours.map((s) => s.value);
    return DEGREES.has(layer) ? diverging(values) : sequential(values, layer.startsWith('wind') ? WIND : undefined);
  }, [ours, layer]);
  const unit = fresh[0]?.unit;
  const digits = 1;
  // snow and rain are amounts: a bar per station, as tall as the amount on one scale for all
  const barColour = BARS[layer];
  const top = barColour ? barTop(ours.map((s) => s.value)) : 1;
  const stations: Station[] = fresh.map((s) => ({
    key: s.series_id,
    lon: s.lon,
    lat: s.lat,
    colour: barColour ?? classes.colours[classes.classOf(s.value)]!,
    bar: barColour ? s.value / top : undefined,
    href: `/series/${s.series_id}`,
    tip: (
      <>
        <b>
          {placeName(s.name, t)}
          {abroad(s) && ` (${s.country})`}
        </b>
        {ownName(s, lang) && <span>{ownName(s, lang)}</span>}
        <span>{formatValue(s.value, s.unit, lang, digits)}</span>
        <span className={css.tipDim}>{formatAge(s.age_s, lang)}</span>
      </>
    ),
  }));

  return (
    <>
      <SloveniaMap base={base.data} stations={[...stations, ...above]} label={t('overview.mapLabel', { layer: name })} />
      <div className={css.mapFoot}>
        {fresh.length > 0 &&
          (barColour ? (
            <ol className={css.barLegend} aria-label={t('overview.legend')}>
              {[top / 4, top / 2, top].map((v) => (
                <li key={v}>
                  <span style={{ height: 3 + (BAR_MAX * (v / top)) / 3, background: barColour }} aria-hidden="true" />
                  {formatValue(v, unit, lang, 1)}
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
            : t('overview.stations', { count: ours.length, n: formatNumber(ours.length, lang) })}
        </span>
      </div>
      <LeftOut
        places={implausible.length}
        title={implausible.map((s) => `${placeName(s.name, t)}: ${formatValue(s.value, s.unit, lang, 3)}`).join('\n')}
      />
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
                .sort((a, b) => Number(abroad(a)) - Number(abroad(b)) || b.value - a.value)
                .map((s) => (
                  <tr key={s.series_id}>
                    <td>
                      <Link to={`/series/${s.series_id}`}>{placeName(s.name, t)}</Link>
                      {abroad(s) && ` (${s.country})`}
                      {ownName(s, lang) && `, ${ownName(s, lang)}`}
                    </td>
                    <td className={css.num}>{formatValue(s.value, s.unit, lang, digits)}</td>
                    <td>{formatAge(s.age_s, lang)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </details>
      )}
      <Attribution credits={latest.data?.attribution} />
    </>
  );
}
