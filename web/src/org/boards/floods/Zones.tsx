// What a flood of a chosen size would reach in the municipality, by the official flood map: how many buildings, and which
// important objects. Counts only: single buildings are for admins, and the water supply is left out.
import type { Map as LeafletMapType } from 'leaflet';
import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useExposure, useMapBase } from '../../../api/queries';
import { Attribution } from '../../../components/Attribution';
import type { Dot } from '../../../components/map/Leaflet';
import { Link } from '../../../components/Link';
import { Answer, Loading } from '../../../components/states';
import board from '../../../dashboard/dashboard.module.css';
import { formatCount, formatNumber } from '../../../format';
import { useTheme } from '../../../hooks';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import { useFocus } from '../../maps/focusOf';
import org from '../../org.module.css';
import { HARDLY, useCover, WHOLE } from '../../useCover';
import '../../words';
import { newestOf, type Gauge, type Place } from './data';
import { flowOf } from './useNow';
import css from './floods.module.css';

const LeafletMap = lazy(() => import('../../../components/map/Leaflet').then((m) => ({ default: m.LeafletMap })));

const SIZES = ['Q10', 'Q100', 'Q500'] as const;
type Size = (typeof SIZES)[number];
const WATER_SUPPLY = new Set(['water_source', 'water_treatment', 'reservoir', 'supply_area']);

export function Zones({ gauges, places }: { gauges: Gauge[]; places: Map<number, Place> }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { municipality } = useOrg();
  const [size, setSize] = useState<Size>('Q100');
  const exposure = useExposure('flood', size, 'category', municipality.entity_id);
  const { cover: coverAt, waitFor } = useCover('flood');
  const cover = coverAt(municipality.entity_id);
  return (
    <section className={org.card} aria-label={t('floods.zones.title')}>
      <h2>{t('floods.zones.title')}</h2>
      <p className={css.lead}>{t('floods.zones.lead', { name: municipality.name })}</p>
      <div className={board.segment} role="group" aria-label={t('floods.zones.size')}>
        {SIZES.map((s) => (
          <button key={s} type="button" aria-pressed={s === size} onClick={() => setSize(s)}>
            {t(`floods.zones.${s}`)}
          </button>
        ))}
      </div>
      <p className={org.quiet}>{t(`floods.zones.means.${size}`)}</p>
      <div className={css.zones}>
        <div className={css.map}>
          <Suspense fallback={<Loading />}>
            <ZoneMap size={size} gauges={gauges} places={places} />
          </Suspense>
        </div>
        <Answer query={waitFor ?? exposure}>
          {(d) => {
            const buildings = d.items.filter((x) => x.subject === 'building');
            const sum = (of: 'n' | 'n_all' | 'people') => buildings.reduce((a, x) => a + (x[of] ?? 0), 0);
            const things = d.items.filter((x) => x.subject === 'entity' && x.n > 0 && !WATER_SUPPLY.has(x.category ?? ''));
            if (cover === 0 || sum('n_all') === 0) return <p className={org.quiet}>{t('exposure.unmappedLong')}</p>;
            if (cover < HARDLY) return <p className={org.quiet}>{t('orgWhatIf.hardly', { share: formatNumber(100 * cover, lang, 1) })}</p>;
            return (
              <div>
                {cover < WHOLE && <p>{t('orgWhatIf.part', { share: formatNumber(100 * cover, lang, 0) })}</p>}
                <dl className={css.counts}>
                  <dt>{t('floods.zones.buildings')}</dt>
                  <dd><b>{formatCount(sum('n'), lang)}</b> <small>{t('floods.zones.ofAll', { n: formatCount(sum('n_all'), lang) })}</small></dd>
                  <dt>{t('floods.zones.people')}</dt>
                  <dd><b>{formatNumber(Math.round(sum('people') / 10) * 10, lang, 0)}</b> <small>{t('floods.zones.estimate')}</small></dd>
                </dl>
                <h3>{t('floods.zones.uses')}</h3>
                <ul className={org.places}>
                  {buildings.filter((x) => x.n > 0).map((x) => (
                    <li key={x.category}><span>{t(`exposure.use.${x.category}`)}</span><b>{formatCount(x.n, lang)}</b></li>
                  ))}
                </ul>
                {things.length > 0 && (
                  <>
                    <h3>{t('floods.zones.things')}</h3>
                    <ul className={org.places}>
                      {things.map((x) => (
                        <li key={x.category}><span>{t(`exposure.facility.${x.category}`)}</span><span><b>{formatCount(x.n, lang)}</b> <small>{t('floods.zones.ofAll', { n: formatCount(x.n_all, lang) })}</small></span></li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            );
          }}
        </Answer>
      </div>
      <p className={org.quiet}>
        {t('floods.zones.note')} <Link to="/objects">{t('floods.zones.map')}</Link>
      </p>
      <Attribution credits={exposure.data?.attribution} />
    </section>
  ); // prettier-ignore
}

function ZoneMap({ size, gauges, places }: { size: Size; gauges: Gauge[]; places: Map<number, Place> }) {
  const { t, i18n } = useTranslation();
  const base = useMapBase();
  const focus = useFocus();
  const [theme] = useTheme();
  const dark = theme === 'dark';
  const [map, setMap] = useState<LeafletMapType | null>(null);
  const within = focus.own;
  useEffect(() => {
    if (!map) return;
    let layer: { remove: () => unknown } | null = null;
    let gone = false;
    void import('../../../components/map/floodZones').then(({ floodTiles }) => {
      if (!gone) layer = floodTiles(size, map.getContainer(), dark, { within, fill: 0.5 }).addTo(map);
    });
    return () => {
      gone = true;
      layer?.remove();
    };
  }, [map, size, dark, within]);
  const dots = useMemo(
    () =>
      gauges.flatMap((g): Dot[] => {
        const at = places.get(g.entity_id);
        const flow = newestOf(g, 'discharge');
        return at?.lon == null || at.lat == null ? [] : [{ id: g.entity_id, lon: at.lon, lat: at.lat, colour: 'var(--field-water)', tip: [placeName(g.name, t), flow ? flowOf(flow.value, i18n.language) : ''].filter(Boolean) }];
      }),
    [gauges, places, t, i18n.language],
  );
  return <LeafletMap inPage base={base.data} dots={dots} cells={[]} cellDeg={0.05} selected={null} basemap="muted" dark={dark} onPick={() => undefined} onMap={setMap} label={t('floods.zones.mapOf')} focus={focus} />;
}
