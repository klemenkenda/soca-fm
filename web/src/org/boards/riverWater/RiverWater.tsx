// "How is the river, and what happens in it over day and night?": the sensors in the water, beside flow and air, the other
// gauges, and what samples showed over the years. What it means is said; whether it is good is not ours to say.
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../../../api/client';
import { useForecast } from '../../../api/queries';
import { Attribution } from '../../../components/Attribution';
import { Link } from '../../../components/Link';
import { Failed, Loading } from '../../../components/states';
import { formatNumber, formatTime } from '../../../format';
import { useNow as useClock } from '../../../hooks';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { useTravel, type Gauge } from '../floods/data';
import floods from '../floods/floods.module.css';
import { Ahead } from './Ahead';
import { Courses, type Course } from './Courses';
import { BACK_DAYS, daysAhead, isOld, kmBetween, NEVER_BELOW_0, QUANTITIES, riverOf, seriesOf, useAir, useHours, useProbe, type Entity, type Quantity } from './data';
import { Meanings } from './Meanings';
import css from './riverWater.module.css';
import { Samples } from './Samples';
import { useGauges } from './useGauges';
import { digitsOf, said } from './useNow';
import './words';

export function RiverWater() {
  const now = useClock(60_000);
  const { places, found, entity } = useProbe(useOrg().municipality.entity_id, now);
  if (places.isError || entity.isError) return <Failed onRetry={() => void (places.isError ? places.refetch() : entity.refetch())} />;
  if (!entity.data) return <Loading />;
  return <Water entity={entity.data} samples={found!.samples.map((x) => x.entity_id)} now={now} />;
}

function Water({ entity, samples, now }: { entity: Entity; samples: number[]; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const river = riverOf(entity);
  const at = useMemo(() => (entity.lon == null || entity.lat == null ? null : { lon: entity.lon, lat: entity.lat }), [entity.lon, entity.lat]);
  const pairs = useTravel(useOrg().municipality.entity_id).data?.items;
  const listed = useMemo(() => [...new Map((pairs ?? []).flatMap((p): [number, Gauge][] => [[p.from_gauge.entity_id, p.from_gauge], [p.to_gauge.entity_id, p.to_gauge]])).values()], [pairs]);
  const { list: gauges, isPending } = useGauges(listed.map((g) => g.entity_id));
  const air = useAir(at, now);
  // the flow at the gauge that is nearest on the same river
  const km = (e: Entity) => (at && e.lon != null && e.lat != null ? kmBetween(at, { lon: e.lon, lat: e.lat }) : Infinity);
  const beside = isPending ? undefined : gauges.filter((e) => river !== null && riverOf(e) === river && seriesOf(e, 'discharge')).sort((a, b) => km(a) - km(b))[0];
  const flow = beside && seriesOf(beside, 'discharge');
  const own = QUANTITIES.flatMap((q) => seriesOf(entity, q) ?? []);
  const hours = useHours([...own.map((s) => s.series_id), ...(flow ? [flow.series_id] : []), ...(air ? [air.series_id] : [])]);

  const ahead = daysAhead(useForecast(own[0]?.series_id ?? 0, own[0]?.quantity === 'water_temperature').data, now);

  const course = (id: number, more: Omit<Course, 'key' | 'data'>): Course[] => {
    const data = hours.of.get(id);
    return data && data.ts.length > 0 ? [{ key: String(id), data, ...more }] : [];
  };
  const [warm, ...others] = own.map((s) => course(s.series_id, { title: t(`riverWater.name.${s.quantity}`), digits: digitsOf(s.quantity as Quantity, hours.of.get(s.series_id)), floor: NEVER_BELOW_0.has(s.quantity ?? '') ? 0 : undefined, unit: s.unit }));
  const courses = [
    ...(warm ?? []).map((c) => ({ ...c, ahead })),
    ...(air ? course(air.series_id, { title: t('riverWater.name.air'), where: t('riverWater.course.far', { place: placeName(air.name, t), km: formatNumber(air.km, lang, 0) }), digits: 1, unit: air.unit }) : []),
    ...(flow ? course(flow.series_id, { title: t('riverWater.name.flow'), where: placeName(beside.name, t), digits: 1, floor: 0, unit: flow.unit }) : []),
    ...others.flat(),
  ];
  const credits = [...new Map([...hours.of.values()].flatMap((d) => d.attribution).map((c: Schemas['Credit']) => [c.source, c])).values()];
  return (
    <div className={floods.page}>
      <p className={floods.lead}>{t('riverWater.lead')}</p>
      <Ahead entity={entity} beside={beside} now={now} />
      <Meanings entity={entity} hours={hours.of} now={now} forecast={ahead.length > 0} />
      <section className={org.card} aria-label={t('riverWater.course.title')}>
        <h2>{t('riverWater.course.title')}</h2>
        <p className={floods.lead}>{t('riverWater.course.lead')}</p>
        {courses.length > 0 ? <Courses courses={courses} now={now} days={BACK_DAYS} /> : !hours.isError && <Loading />}
        {hours.isError && <p className={org.quiet} role="alert">{t('riverWater.course.missing')}</p>}
        <p className={org.quiet}>{t('riverWater.course.note')} {ahead.length > 0 && t('riverWater.course.dashed')}</p>
        <Attribution credits={credits} />
      </section>
      <Elsewhere entity={entity} gauges={gauges} now={now} />
      <Samples ids={samples} river={river} />
    </div>
  ); // prettier-ignore
}

/** The temperature of the water at the gauges, where ARSO measures it: the sensors stand beside one of them. */
function Elsewhere({ entity, gauges, now }: { entity: Entity; gauges: Entity[]; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const rows = [entity, ...gauges].flatMap((e) => {
    const s = seriesOf(e, 'water_temperature');
    return s && !isOld(s.latest.ts, now) ? [{ e, s }] : [];
  });
  if (rows.length < 2) return null;
  const credits = [...new Map(rows.flatMap(({ e }) => e.attribution).map((c) => [c.source, c])).values()];
  return (
    <section className={org.card} aria-label={t('riverWater.others.title')}>
      <h2>{t('riverWater.others.title')}</h2>
      <ul className={org.places}>
        {rows.map(({ e, s }) => (
          <li key={e.entity_id} className={e === entity ? css.own : undefined}>
            <span>
              <Link to={`/entities/${e.entity_id}`}>{placeName(e.name, t)}</Link>
              {e !== entity && riverOf(e) && <small> {riverOf(e)}</small>}
            </span>
            <b>{said(s.latest.value, s.unit, 1, lang)}</b>
            <small>{formatTime(s.latest.ts, lang)}</small>
          </li>
        ))}
      </ul>
      <p className={org.quiet}>{t('riverWater.others.note')}</p>
      <Attribution credits={credits} />
    </section>
  );
}
