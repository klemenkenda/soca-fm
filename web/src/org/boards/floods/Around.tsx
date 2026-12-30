// The rain so far and the water in the ground: what feeds the rivers, as far as it is measured in the municipality.
import { useQueries } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { api, unwrap } from '../../../api/client';
import { useForecastSeries } from '../../../api/queries';
import { Attribution } from '../../../components/Attribution';
import { Link } from '../../../components/Link';
import { formatNumber, formatTime, formatUnit } from '../../../format';
import { placeName } from '../../../placeName';
import { useLatestIn } from '../../api';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { isOld } from './data';

const HALF_DAY = 12 * 3_600_000;
/** ARSO's running total of the rain begins anew at 6 and 18 UTC; the value of that hour still closes the twelve hours before. */
export const totalSince = (ts: string) => new Date(Math.floor((Date.parse(ts) - 1 - HALF_DAY / 2) / HALF_DAY) * HALF_DAY + HALF_DAY / 2).toISOString();

export function Rain({ now }: { now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const latest = useLatestIn('precipitation', useOrg().ids);
  const places = (latest.data?.items ?? []).filter((x) => !isOld(x.ts, now));
  const totals = useQueries({
    queries: places.map((p) => ({
      queryKey: ['entity', p.entity_id, lang],
      queryFn: () => unwrap(api.GET('/api/v1/entities/{entity_id}', { params: { path: { entity_id: p.entity_id } } })),
      refetchInterval: 600_000,
    })),
  });
  // the reading itself is of ten minutes only, and is not to be added up
  const rows = places.flatMap((p, i) => {
    const series = totals[i]!.data?.series.find((s) => s.variable === 'tp_12h_acc');
    return series?.latest?.value != null && !isOld(series.latest.ts, now) ? [{ p, id: series.series_id, ts: series.latest.ts, value: series.latest.value }] : [];
  });
  if (rows.length === 0) return null;
  return (
    <section className={org.card} aria-label={t('floods.rain.title')}>
      <h2>{t('floods.rain.title')}</h2>
      <ul className={org.places}>
        {rows.map(({ p, id, ts, value }) => (
          <li key={p.entity_id}>
            <Link to={`/entities/${p.entity_id}`}>{placeName(p.name, t)}</Link>
            <Link to={`/series/${id}`}><b>{formatNumber(value, lang, 1)} {formatUnit('mm')}</b></Link>
            <small>{t('floods.rain.since', { from: formatTime(totalSince(ts), lang), to: formatTime(ts, lang) })}</small>
          </li>
        ))}
      </ul>
      <p className={org.quiet}>{t('floods.rain.note')}</p>
      <Attribution credits={latest.data?.attribution} />
    </section>
  ); // prettier-ignore
}

export function Wells() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const list = useForecastSeries('groundwater', useOrg().ids);
  const wells = (list.data?.items ?? []).filter((s) => s.quantity === 'groundwater_level_rel_surface' && s.unit === 'cm' && s.measured != null && s.measured_at);
  if (wells.length === 0) return null;
  return (
    <section className={org.card} aria-label={t('floods.wells.title')}>
      <h2>{t('floods.wells.title')}</h2>
      <ul className={org.places}>
        {wells.map((s) => (
          <li key={s.series_id}>
            <Link to={`/series/${s.series_id}`}>{placeName(s.place ?? '', t)}</Link>
            <b>{t('floods.wells.below', { depth: formatNumber(-s.measured! / 100, lang, 2) })}</b>
            <small>{formatTime(s.measured_at!, lang)}</small>
          </li>
        ))}
      </ul>
      <p className={org.quiet}>{t('floods.wells.note')}</p>
      <Attribution credits={list.data?.attribution} />
    </section>
  ); // prettier-ignore
}
