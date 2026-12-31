// The rivers as a scheme: from the upper gauges through the confluence to the lowest one, each with its flow and level now,
// and between them how long high water usually takes.
import { useTranslation } from 'react-i18next';

import { Link } from '../../../components/Link';
import type { Schemas } from '../../../api/client';
import { ageSeconds, formatAge, formatNumber, formatSoon, formatTime, formatUnit } from '../../../format';
import { placeName } from '../../../placeName';
import { byRiver, fromFile, isNow, newestOf, peakAhead, reached, trendOf, type Gauge, type GaugeThere, type Pair, type Place, type Reach } from './data';
import { flowOf } from './useNow';
import css from './floods.module.css';

interface Props {
  reaches: Reach[];
  places: Map<number, Place>;
  flows: Map<number, Schemas['SeriesChart']>;
  now: number;
}

export function Scheme(props: Props) {
  const { reaches } = props;
  return (
    <div className={css.scheme}>
      {reaches.filter((r) => r.on === null).map((r) => <Fork key={r.gauges[0]!.entity_id} reach={r} {...props} />)}
    </div>
  ); // prettier-ignore
}

/** Gauges of which no travel time is known, those of one river under one heading. `marks`: the high-water levels by series, for those
 * whose curve is not here. */
export function Apart({ gauges, flows, marks, now }: { gauges: GaugeThere[]; flows: Props['flows']; marks?: Map<number, number[]>; now: number }) {
  return (
    <ul className={css.apart}>
      {byRiver(gauges).map((group) => (
        <li key={group[0]!.entity_id} data-many={group.length > 1 || undefined}>
          {group[0]!.river && <h3>{group[0]!.river}</h3>}
          <div>
            {group.map((g) => (
              <GaugeNow key={g.entity_id} gauge={g} chart={flows.get(g.entity_id)} marks={marks?.get(newestOf(g, 'discharge')?.series_id ?? -1)} now={now} />
            ))}
          </div>
        </li>
      ))}
    </ul>
  );
}

function Fork({ reach, ...props }: Props & { reach: Reach }) {
  const above = props.reaches.filter((r) => r.on?.to_gauge.entity_id === reach.gauges[0]!.entity_id && r !== reach);
  if (above.length === 0) return <Stretch reach={reach} {...props} />;
  return (
    <div className={css.fork}>
      <div className={css.above}>
        {above.map((r) => <Fork key={r.gauges[0]!.entity_id} reach={r} {...props} />)}
      </div>
      <Stretch reach={reach} {...props} />
    </div>
  ); // prettier-ignore
}

function Stretch({ reach, places, flows, now }: Props & { reach: Reach }) {
  const { t } = useTranslation();
  const river = places.get(reach.gauges.at(-1)!.entity_id)?.river;
  return (
    <section className={css.stretch} aria-label={river ?? reach.gauges.map((g) => g.name).join(', ')}>
      {river && <h3>{river}</h3>}
      <ol>
        {reach.gauges.map((g, i) => {
          const next = reach.between[i] ?? reach.on;
          return (
            <li key={g.entity_id}>
              <GaugeNow gauge={g} chart={flows.get(g.entity_id)} now={now} />
              {next && (
                <p className={css.way}>
                  {t('floods.way.to', { place: next.to_gauge.name })} <Way pair={next} />
                </p>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Way({ pair }: { pair: Pair }) {
  const { t, i18n } = useTranslation();
  const number = (v: number) => formatNumber(v, i18n.language, 1);
  if (pair.below_hours != null) return <b>{t('floods.way.below', { count: pair.below_hours, n: number(pair.below_hours) })}</b>;
  if (!pair.hours) return <>{t('floods.way.unknown')}</>;
  return (
    <>
      <b>{t('floods.way.usually', { n: number(pair.hours.median) })}</b> <small>{t('floods.way.half', { low: number(pair.hours.low), high: number(pair.hours.high) })}</small>
    </>
  );
}

function GaugeNow({ gauge, chart, marks, now }: { gauge: Gauge; chart?: Schemas['SeriesChart']; marks?: number[]; now: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const flow = newestOf(gauge, 'discharge');
  const level = newestOf(gauge, 'water_level');
  const newest = flow ?? level;
  const old = newest ? !isNow(newest, now) : true;
  const above = !flow || old ? null : chart ? reached(flow.value, chart.rules) : marks?.length ? marks.filter((m) => flow.value >= m).length : null;
  const trend = !old && chart ? trendOf(chart.data.ts, chart.data.value) : null;
  const peak = chart && !old ? peakAhead(chart, now) : null;
  const height = (v: Gauge['newest'][number]) => (
    <Link to={`/series/${v.series_id}`}>{t('floods.level', { value: `${formatNumber(v.value, lang, 0)} ${formatUnit(v.unit)}` })}</Link>
  );
  const marked = !old && level?.marks?.some((m) => level.value >= m.value);
  return (
    <div className={css.gauge} data-level={above || (marked ? 1 : undefined)} data-old={old || undefined}>
      <Link to={`/entities/${gauge.entity_id}`}>{placeName(gauge.name, t)}</Link>
      <p className={css.flow}>
        {flow ? <Link to={`/series/${flow.series_id}`}>{flowOf(flow.value, lang)}</Link> : level ? height(level) : t('floods.noFlow')}
        {trend && <span className={css.trend}> {t(`floods.trend.${trend}`)}</span>}
      </p>
      <p className={css.small}>
        {flow && level && isNow(level, now) && height(level)}
        {old && newest && <span>{fromFile(newest) ? t('floods.fromFile', { time: formatTime(newest.ts, lang) }) : formatAge(ageSeconds(newest.ts, now), lang)}</span>}
      </p>
      {level?.marks?.map((m) => (
        <p key={m.name} className={css.state}>{t(!old && level.value >= m.value ? 'floods.mark.over' : 'floods.mark.from', { name: m.name, value: `${formatNumber(m.value, lang)} ${formatUnit(level.unit)}` })}</p>
      ))}
      {above !== null && <p className={css.state}>{t(`floods.state.${Math.min(above, 3)}`)}</p>}
      {peak && flow && peak.value > flow.value * 1.1 && (
        <p className={css.small}>{t('floods.ahead', { flow: flowOf(peak.value, lang), high: flowOf(peak.high, lang), time: formatSoon(peak.at, lang) })}{peak.ends && ` ${t('floods.ends')}`}</p>
      )}
    </div>
  );
}
