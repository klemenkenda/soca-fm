// "How is our air, when is it bad, and why?": the dust sensors of the municipality beside the nearest official station,
// and what the noise sensors say.
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import { Link } from '../../../components/Link';
import { Answer } from '../../../components/states';
import status from '../../../components/status/status.module.css';
import { dateFormat, formatNumber, formatValue } from '../../../format';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import org from '../../org.module.css';
import { sharedTime, spanOf } from '../hours';
import { Columns } from './Columns';
import { having, picturedOf, placesOf, QUANTITIES, useAirNoise, verdict, whoOf, type AirNoise, type AirPlace, type Found, type Quantity } from './data';
import { Gases } from './Gases';
import { dustOf, levelOf } from './useNow';
import css from './air.module.css';
import './words';

export function AirAndNoise() {
  const { slug, neighbours } = useOrg();
  const answer = useAirNoise(slug, neighbours.length > 0 ? 'around' : 'own');
  return <Answer query={answer}>{(data) => <Board data={data} />}</Answer>;
}

function Board({ data }: { data: AirNoise }) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<Quantity>('pm2_5');
  const [picked, setPicked] = useState<number | null>(null);
  const all = placesOf(data);
  const there = QUANTITIES.filter((q) => all.some((p) => p[q]));
  const quantity = there.includes(chosen) ? chosen : (there[0] ?? 'pm2_5');
  const found: Found[] = all.flatMap((place) => (place[quantity] ? [{ place, dust: place[quantity] }] : []));
  const { shown, rest, third } = picturedOf(found, picked);
  const local = data.places.length > 0;
  return (
    <div className={css.page}>
      {local && (
        <>
          <div className={status.choice} role="group" aria-label={t('airNoise.which')}>
            {there.map((q) => (
              <button key={q} type="button" aria-pressed={q === quantity} onClick={() => setChosen(q)}>
                {t(`airNoise.${q}`)}
              </button>
            ))}
          </div>
          <p className={css.lead}>{t('airNoise.note')}</p>
          <Today data={data} quantity={quantity} found={found} />
          {rest.length > 0 && (
            <div className={css.pick}>
              <p>{t('airNoise.pick.lead', { n: shown.length, all: found.length })}</p>
              <label>
                {t('airNoise.pick.label')}{' '}
                <select value={third ?? ''} onChange={(e) => setPicked(Number(e.target.value))}>
                  {rest.map(({ place }) => (
                    <option key={place.entity_id} value={place.entity_id}>
                      {placeName(place.name, t)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
          <Days data={data} quantity={quantity} found={shown} />
          <Hours found={shown} />
          <Why data={data} found={having(shown, found, ({ dust }) => dust.calm || dust.inversion)} />
          <Years found={found} shown={shown} />
        </>
      )}
      {data.gases && <Gases gases={data.gases} />}
      <Noise data={data} />
      <Attribution credits={data.attribution} />
    </div>
  );
}

function Part({ title, lead, children }: { title: string; lead?: string; children: ReactNode }) {
  return (
    <section className={org.card} aria-label={title}>
      <h2>{title}</h2>
      {lead && <p className={css.lead}>{lead}</p>}
      {children}
    </section>
  );
}

/** A place with what it is: a sensor or the official station, and whether it is a neighbour's. */
function Name({ place, series }: { place: AirPlace; series?: number }) {
  const { t } = useTranslation();
  return (
    <span className={css.name}>
      <Link to={series ? `/series/${series}` : `/entities/${place.entity_id}`}>{placeName(place.name, t)}</Link>
      <small>{[t(place.official ? 'airNoise.official' : 'airNoise.sensorShort'), !place.own && t('airNoise.beside')].filter(Boolean).join(', ')}</small>
    </span>
  );
}

function Limits({ data, quantity }: { data: AirNoise; quantity: Quantity }) {
  const { t, i18n } = useTranslation();
  return (
    <p className={css.limits}>
      {(data.limits[quantity] ?? []).map((l) => (
        <span key={l.who}>
          {t(`airNoise.limits.${l.who}${l.from_year ? '_later' : ''}`, { value: dustOf(l.value, i18n.language), year: l.from_year })}
        </span>
      ))}
    </p>
  );
}

const linesOf = (data: AirNoise, quantity: Quantity) => (data.limits[quantity] ?? []).map((l) => l.value);

function Today({ data, quantity, found }: { data: AirNoise; quantity: Quantity; found: Found[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const who = whoOf(data, quantity);
  const lines = linesOf(data, quantity);
  const top = 1.08 * Math.max(...lines, ...found.map((f) => f.dust.last_24h ?? 0));
  const hour = sharedTime(found.map((f) => f.dust.ts));
  return (
    <Part title={t('airNoise.today.title')}>
      {hour && <p className={css.when}>{t('airNoise.today.at', { hour: spanOf(hour) })}</p>}
      <Limits data={data} quantity={quantity} />
      <ul className={css.rows}>
        {found.map(({ place, dust }) => (
          <li key={place.entity_id}>
            <Name place={place} series={dust.series_id} />
            <span className={css.track} aria-hidden="true">
              {lines.map((l) => <i key={l} style={{ left: `${(100 * l) / top}%` }} />)}
              {dust.last_24h != null && <b data-above={dust.last_24h > who || undefined} style={{ width: `${(100 * dust.last_24h) / top}%` }} />}
            </span>
            <span className={css.value}>
              <b>{dust.last_24h != null ? dustOf(dust.last_24h, lang) : t('airNoise.today.none')}</b>
              <small>
                {dust.value != null && t('airNoise.today.hour', { value: dustOf(dust.value, lang) })}
                {dust.value != null && dust.ts !== hour && ` (${spanOf(dust.ts)})`}
                {place.wind?.value != null && `, ${t('airNoise.today.wind', { value: formatValue(place.wind.value, 'm/s', lang) })}`}
              </small>
            </span>
          </li>
        ))}
      </ul>
    </Part>
  ); // prettier-ignore
}

/** Small pictures of the same scale, one for each place. */
function Each({ found, children }: { found: Found[]; children: (f: Found) => ReactNode }) {
  return (
    <div className={css.each}>
      {found.map((f) => (
        <figure key={f.place.entity_id}>
          <figcaption>
            <Name place={f.place} />
          </figcaption>
          {children(f)}
        </figure>
      ))}
    </div>
  );
}

function Days({ data, quantity, found }: { data: AirNoise; quantity: Quantity; found: Found[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const day = dateFormat(lang, { weekday: 'short', day: 'numeric', month: 'numeric', timeZone: 'UTC' });
  const who = whoOf(data, quantity);
  const top = 1.08 * Math.max(who, ...found.flatMap((f) => f.dust.days.map((d) => d.value ?? 0)));
  return (
    <Part title={t('airNoise.days.title')} lead={t('airNoise.days.lead')}>
      <Limits data={data} quantity={quantity} />
      <Each found={found}>
        {({ place, dust }) => {
          const known = dust.days.filter((d) => d.value != null);
          const [first, last] = [dust.days[0], dust.days.at(-1)];
          return (
            <>
              <Columns
                label={placeName(place.name, t)}
                top={top}
                lines={linesOf(data, quantity)}
                above={who}
                columns={dust.days.map((d) => ({ key: d.day, value: d.value, label: d.value != null ? t('airNoise.days.of', { day: day.format(Date.parse(d.day)), value: dustOf(d.value, lang) }) : t('airNoise.days.empty', { day: day.format(Date.parse(d.day)) }) }))}
              />
              <p className={css.ends} aria-hidden="true">
                <span>{first && day.format(Date.parse(first.day))}</span>
                <span>{last && day.format(Date.parse(last.day))}</span>
              </p>
              <small>{t('airNoise.days.above', { count: known.filter((d) => d.value! > who).length, n: known.filter((d) => d.value! > who).length, of: known.length })}</small>
            </>
          );
        }}
      </Each>
    </Part>
  ); // prettier-ignore
}

function Hours({ found }: { found: Found[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const top = 1.08 * Math.max(1, ...found.flatMap((f) => f.dust.by_hour?.means.map((m) => m ?? 0) ?? []));
  return (
    <Part title={t('airNoise.hours.title')} lead={t('airNoise.hours.lead')}>
      <Each found={found}>
        {({ place, dust: { by_hour: by } }) => {
          if (!by) return <p className={org.quiet}>{t('airNoise.hours.few')}</p>;
          const worst = by.means.reduce<number>((best, m, h) => ((m ?? -1) > (by.means[best] ?? -1) ? h : best), 0);
          return (
            <>
              <Columns
                label={placeName(place.name, t)}
                top={top}
                columns={by.means.map((m, h) => ({ key: h, value: m, label: m != null ? t('airNoise.hours.of', { hour: h, next: h + 1, value: dustOf(m, lang) }) : t('airNoise.hours.empty', { hour: h }) }))}
              />
              <p className={css.ends} aria-hidden="true">
                <span>0 h</span>
                <span>12 h</span>
                <span>24 h</span>
              </p>
              <small>{[t('airNoise.hours.from', { count: by.days, n: by.days }), by.means[worst] != null && t('airNoise.hours.worst', { hour: worst, next: worst + 1 })].filter(Boolean).join(', ')}</small>
            </>
          );
        }}
      </Each>
    </Part>
  ); // prettier-ignore
}

/** Two bars, one under the other, on one scale. */
function Two({ rows, top }: { rows: { label: string; value: number; note: string }[]; top: number }) {
  const { i18n } = useTranslation();
  return (
    <ul className={css.two}>
      {rows.map((r) => (
        <li key={r.label}>
          <span>{r.label}</span>
          <span className={css.track} aria-hidden="true">
            <b style={{ width: `${(100 * r.value) / top}%` }} />
          </span>
          <span className={css.value}>
            <b>{dustOf(r.value, i18n.language)}</b>
            <small>{r.note}</small>
          </span>
        </li>
      ))}
    </ul>
  );
}

function Why({ data, found }: { data: AirNoise; found: Found[] }) {
  const { t, i18n } = useTranslation();
  const rows = found.flatMap(({ place, dust }) => (['calm', 'inversion'] as const).flatMap((kind) => (dust[kind] ? [{ place, kind, c: dust[kind] }] : [])));
  if (rows.length === 0) return null;
  const top = Math.max(1, ...rows.flatMap(({ c }) => [c.mean, c.mean_else]));
  const hours = (n: number) => t('airNoise.why.hours', { count: n, n });
  return (
    <Part title={t('airNoise.why.title')} lead={t('airNoise.why.lead')}>
      <div className={css.pairs}>
        {rows.map(({ place, kind, c }) => {
          const says = verdict(c);
          return (
            <figure key={`${place.entity_id}${kind}`}>
              <figcaption>
                <Name place={place} />
              </figcaption>
              <Two
                top={top}
                rows={[
                  { label: t(`airNoise.why.${kind}`), value: c.mean, note: hours(c.hours) },
                  { label: t(`airNoise.why.${kind}Else`), value: c.mean_else, note: hours(c.hours_else) },
                ]}
              />
              <p className={css.says}>{t(`airNoise.why.${says}`, { times: formatNumber(c.mean / Math.max(c.mean_else, 0.1), i18n.language, 1) })}</p>
            </figure>
          );
        })}
      </div>
      {data.heights.length > 0 && <p className={org.quiet}>{t('airNoise.why.heights', { low: data.heights[0], high: data.heights.at(-1) })}</p>}
    </Part>
  ); // prettier-ignore
}

/** Only of places that have measured long enough; as long as that is the official station alone, it says so. */
function Years({ found, shown }: { found: Found[]; shown: Found[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const has = ({ dust }: Found) => dust.weekdays || dust.seasons;
  const long = having(shown, found, has);
  if (long.length === 0) return null;
  const day = dateFormat(lang, { day: 'numeric', month: 'numeric', year: 'numeric', timeZone: 'UTC' });
  // 5 January 2026 was a Monday
  const names = Array.from({ length: 7 }, (_, i) => dateFormat(lang, { weekday: 'long', timeZone: 'UTC' }).format(Date.UTC(2026, 0, 5 + i)));
  const only = found.filter(has).every(({ place }) => place.official);
  return (
    <Part title={t('airNoise.years.title')}>
      {long.map(({ place, dust }) => {
        const top = 1.08 * Math.max(1, ...(dust.weekdays ?? []), ...(dust.seasons ?? []).map((s) => s.mean));
        const said = { place: placeName(place.name, t), first: dust.first && day.format(Date.parse(dust.first)), last: dust.last && day.format(Date.parse(dust.last)) };
        return (
          <div key={place.entity_id}>
            <p className={css.lead}>{t(only ? 'airNoise.years.official' : 'airNoise.years.own', said)}</p>
            <div className={css.pairs}>
              {dust.weekdays && (
                <figure>
                  <figcaption>{t('airNoise.years.week')}</figcaption>
                  <Columns label={t('airNoise.years.week')} top={top} columns={dust.weekdays.map((v, i) => ({ key: i, value: v, label: t('airNoise.days.of', { day: names[i], value: dustOf(v, lang) }) }))} />
                  <p className={`${css.ends} ${css.week}`} aria-hidden="true">
                    {names.map((n) => <span key={n}>{n.slice(0, 3)}</span>)}
                  </p>
                </figure>
              )}
              {dust.seasons && (
                <figure>
                  <figcaption>{t('airNoise.years.season')}</figcaption>
                  <Two top={top} rows={dust.seasons.map((s, i) => ({ label: t(i === 0 ? 'airNoise.years.cold' : 'airNoise.years.warm'), value: s.mean, note: t('airNoise.years.days', { count: s.days, n: s.days }) }))} />
                </figure>
              )}
            </div>
          </div>
        );
      })}
    </Part>
  ); // prettier-ignore
}

function Noise({ data }: { data: AirNoise }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  if (data.noise.length === 0) return null;
  const day = dateFormat(lang, { day: 'numeric', month: 'numeric', timeZone: 'UTC' });
  return (
    <Part title={t('airNoise.noise.title')} lead={t('airNoise.noise.lead')}>
      <ul className={css.noise}>
        {data.noise.map((p) => (
          <li key={p.entity_id}>
            <span className={css.name}>
              <Link to={`/entities/${p.entity_id}`}>{placeName(p.name, t)}</Link>
              {!p.own && <small>{t('airNoise.beside')}</small>}
            </span>
            {(['all_day', 'night'] as const).map((kind) => {
              const known = p[kind].flatMap((d) => (d.value != null ? [{ day: d.day, value: d.value }] : []));
              const last = known.at(-1);
              if (!last) return null;
              const values = known.map((d) => d.value);
              return (
                <span key={kind} className={css.level}>
                  <span>{t(`airNoise.noise.${kind}`)}</span>
                  <b>{levelOf(last.value, lang)}</b>
                  <small>{t('airNoise.noise.last', { day: day.format(Date.parse(last.day)) })}</small>
                  {known.length > 1 && <small>{t('airNoise.noise.range', { low: levelOf(Math.min(...values), lang), high: levelOf(Math.max(...values), lang), n: known.length })}</small>}
                </span>
              );
            })}
          </li>
        ))}
      </ul>
    </Part>
  ); // prettier-ignore
}
