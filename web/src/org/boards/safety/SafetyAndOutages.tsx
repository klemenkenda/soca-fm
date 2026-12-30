// "What happens here, is it more than usual, and more than next door?": what goes on and is announced, the interventions
// of the 112 system, the accidents of the police and the earthquakes.
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import { useReader } from '../../../components/events/EventPhases';
import { Link } from '../../../components/Link';
import { Answer } from '../../../components/states';
import status from '../../../components/status/status.module.css';
import { lineOf, tell } from '../../../eventLine';
import { dateFormat, formatLocalDay, formatNumber } from '../../../format';
import { useNow } from '../../../hooks';
import { placeName } from '../../../placeName';
import { useOrg } from '../../context';
import { useCutsGap } from '../../useCutsGap';
import org from '../../org.module.css';
import { Columns } from './Columns';
import { inOne, outlierOf, PAST, useSafety, usualOf, useWatched, yearsOf, type Safety } from './data';
import css from './safety.module.css';
import './words';

const DAY = 86_400_000;
/** Of what is over, so many lines; the rest is on the page of the events. */
const MOST = 8;
const KINDS = ['all', 'fire', 'transport', 'natural', 'assistance', 'hazmat', 'rescue', 'false_alarm', 'other'];

export function SafetyAndOutages() {
  const { slug } = useOrg();
  // the comparison is the point here, so the neighbours are asked for also when the page shows the municipality alone
  const answer = useSafety(slug, 'around');
  return (
    <div className={css.page}>
      <Answer query={answer}>
        {(data) => (
          <>
            <Ahead data={data} />
            <Calls data={data} />
            <Months data={data} />
            <Rates data={data} />
            <Crashes data={data} />
            <Quakes data={data} />
            <Sources data={data} />
          </>
        )}
      </Answer>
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

/** What goes on, comes and was, of the last 30 days. */
function useAhead() {
  const { ids } = useOrg();
  // the same all day, or the list would be asked for anew with every tick of the clock
  const start = new Date(Math.floor(useNow() / DAY) * DAY - 30 * DAY).toISOString();
  return { start, now: useWatched('now', ids), coming: useWatched('coming', ids), over: useWatched('over', ids, start) };
}

/** Of all parts of the page together, once and at its end. */
function Sources({ data }: { data: Safety }) {
  const { now, coming, over } = useAhead();
  const all = [data.attribution, now.credits, coming.credits, over.credits].flat();
  return <Attribution credits={all.filter((c, i) => all.findIndex((x) => x.source === c.source) === i)} />;
}

function Ahead({ data }: { data: Safety }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const reader = useReader();
  const { ids } = useOrg();
  const gap = useCutsGap(ids);
  const { start, now, coming, over } = useAhead();
  const ahead = now.items && coming.items && inOne(now.items, coming.items);
  const lists = [['now', ahead?.now], ['coming', ahead?.coming], ['over', over.items?.slice(0, MOST)]] as const; // prettier-ignore
  const n = over.items?.length ?? 0;
  const { power_cuts: cuts, meteoalarm: warnings } = data.since;
  return (
    <Part title={t('orgSafety.ahead.title')}>
      {now.items?.length === 0 && coming.items?.length === 0 && <p className={org.quiet}>{t('orgSafety.ahead.none')}</p>}
      {lists.map(([phase, items]) =>
        !items || (items.length === 0 && phase !== 'over') ? null : (
          <div key={phase}>
            <h3>{t(`orgSafety.ahead.${phase === 'over' && n > MOST ? 'newest' : phase}`)}</h3>
            {items.length === 0 && <p className={org.quiet}>{t('orgSafety.ahead.noneOver')}</p>}
            <ul className={css.lines}>
              {items.map((e) => <li key={e.event_id}><Link to={`/events/${e.event_id}`}>{lineOf(tell(e, reader))}</Link></li>)}
            </ul>
            {phase === 'over' && <p><Link to={`/events?${PAST.map((x) => `type=${x}`).join('&')}&from=${start.slice(0, 10)}`}>{t(`orgSafety.ahead.${over.more ? 'more' : 'all'}`, { n })}</Link></p>}
          </div>
        ),
      )}
      {gap.text && <p>{gap.text}</p>}
      {cuts && warnings && !gap.whole && <p className={org.quiet}>{t('orgSafety.ahead.since', { cuts: formatLocalDay(cuts, lang), warnings: formatLocalDay(warnings, lang) })}</p>}
    </Part>
  ); // prettier-ignore
}

/** To the single events of the newest year that is counted, up to the last day of the count. */
function Singly({ type, until }: { type: string; until: string }) {
  const { t } = useTranslation();
  const year = until.slice(0, 4);
  return <p><Link to={`/events?type=${type}&from=${year}-01-01&to=${until}`}>{t('orgSafety.singly', { year })}</Link></p>;
}

/** Every fifth year has its number under it. */
const markOf = (year: number) => (year % 5 === 0 ? String(year) : undefined);

/** By year in the municipality itself, all kinds or one. */
function Calls({ data }: { data: Safety }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [kind, setKind] = useState('all');
  const calls = data.interventions;
  const own = data.towns.find((x) => x.own);
  if (!calls || !own) return null;
  const known = KINDS.filter((k) => yearsOf(calls, own.entity_id, k).some((n) => n > 0));
  const values = yearsOf(calls, own.entity_id, kind);
  const usual = usualOf(calls, values);
  const out = outlierOf(calls, values);
  const peak = kind === 'all' && out && calls.peak?.year === out.year ? calls.peak : null;
  const month = dateFormat(lang, { month: 'long', year: 'numeric', timeZone: 'UTC' });
  const until = new Date(`${calls.until}T00:00:00Z`);
  const whole = calls.until.endsWith('-12-31');
  const day = dateFormat(lang, { day: 'numeric', month: 'numeric', timeZone: 'UTC' }).format(until);
  return (
    <Part title={t('orgSafety.calls.title')} lead={t('orgSafety.calls.lead')}>
      <div className={status.choice} role="group" aria-label={t('orgSafety.calls.pick')}>
        {known.map((k) => (
          <button key={k} type="button" aria-pressed={k === kind} onClick={() => setKind(k)}>
            {t(`orgSafety.kinds.${k}`)}
          </button>
        ))}
      </div>
      <Columns
        label={t(`orgSafety.kinds.${kind}`)}
        columns={calls.years.map((year, i) => {
          const part = !whole && i === calls.years.length - 1;
          return { key: year, mark: markOf(year), value: values[i]!, part, label: t(part ? 'orgSafety.calls.part' : 'orgSafety.calls.year', { year, day, n: formatNumber(values[i]!, lang, 0) }) };
        })}
      />
      {usual !== null && calls.rate_years && <p>{t('orgSafety.calls.usual', { kind: t(`orgSafety.kinds.${kind}`), n: formatNumber(usual, lang, 1), from: calls.rate_years[0], to: calls.rate_years[1] })}</p>}
      {out && (
        <p>
          {t('orgSafety.calls.out', { year: out.year, n: formatNumber(out.n, lang, 0) })}
          {peak && ` ${t('orgSafety.calls.peak', { month: month.format(Date.parse(peak.month)), n: formatNumber(peak.month_n, lang, 0) })}`}
          {peak?.kind && ` ${t('orgSafety.calls.most', { kind: t(`orgSafety.kinds.${peak.kind}`), n: formatNumber(peak.kind_n ?? 0, lang, 0) })}`}
        </p>
      )}
      {/* "other" has what is never listed singly */}
      {kind !== 'other' && <Singly type={kind === 'all' ? 'intervention' : `intervention_${kind}`} until={calls.until} />}
    </Part>
  ); // prettier-ignore
}

function Months({ data }: { data: Safety }) {
  const { t, i18n } = useTranslation();
  const months = data.interventions?.months ?? [];
  if (months.length === 0) return null;
  const name = dateFormat(i18n.language, { month: 'long', year: 'numeric', timeZone: 'UTC' });
  // twice a year, under its own column
  const short = dateFormat(i18n.language, { month: 'short', year: 'numeric', timeZone: 'UTC' });
  return (
    <Part title={t('orgSafety.months.title')} lead={t('orgSafety.months.lead')}>
      <Columns
        label={t('orgSafety.months.title')}
        columns={months.map((m) => ({ key: m.month, mark: /-0[17]-/.test(m.month) ? short.format(Date.parse(m.month)) : undefined, value: m.n, usual: m.usual, label: t('orgSafety.months.of', { month: name.format(Date.parse(m.month)), n: m.n, usual: m.usual }) }))}
      />
    </Part>
  );
}

/** A bar for each municipality, the portal's own first and marked; one scale in each of the two lists. */
function Rates({ data }: { data: Safety }) {
  const { t, i18n } = useTranslation();
  const lists = [['calls', data.interventions], ['crashes', data.accidents]] as const; // prettier-ignore
  const years = data.interventions?.rate_years ?? data.accidents?.rate_years;
  if (data.towns.length < 2 || !years) return null;
  return (
    <Part title={t('orgSafety.rate.title')} lead={t('orgSafety.rate.lead', { from: years[0], to: years[1] })}>
      <div className={css.each}>
        {lists.map(([name, counted]) => {
          const rows = data.towns.flatMap((town) => {
            const rate = counted?.towns.find((x) => x.entity_id === town.entity_id)?.rate;
            return rate != null ? [{ town, rate }] : [];
          });
          if (rows.length === 0) return null;
          const top = Math.max(...rows.map((r) => r.rate), 0.1);
          return (
            <figure key={name}>
              <figcaption>{t(`orgSafety.rate.${name}`)}</figcaption>
              <ul className={css.rows}>
                {rows.map(({ town, rate }) => (
                  <li key={town.entity_id} data-own={town.own || undefined}>
                    <span>{placeName(town.name, t)}</span>
                    <span className={css.track} aria-hidden="true">
                      <b style={{ width: `${(100 * rate) / top}%` }} />
                    </span>
                    <b>{formatNumber(rate, i18n.language, 1)}</b>
                  </li>
                ))}
              </ul>
            </figure>
          );
        })}
      </div>
    </Part>
  );
}

function Crashes({ data }: { data: Safety }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const found = data.accidents;
  const own = found?.towns.find((x) => data.towns.some((town) => town.own && town.entity_id === x.entity_id));
  if (!found || !own) return null;
  const at = found.rate_years ? found.years.indexOf(found.rate_years[1]!) : -1;
  const said = (i: number) => ({ year: found.years[i], n: own.all[i], injured: own.injured[i], dead: own.dead[i] });
  return (
    <Part title={t('orgSafety.crashes.title')} lead={t('orgSafety.crashes.lead', { day: dateFormat(lang, { dateStyle: 'medium', timeZone: 'UTC' }).format(Date.parse(found.until)) })}>
      <Columns
        label={t('orgSafety.crashes.title')}
        columns={found.years.map((year, i) => ({ key: year, mark: markOf(year), value: own.all[i]!, part: i === found.years.length - 1 && !found.until.endsWith('-12-31'), label: t('orgSafety.crashes.year', said(i)) }))}
      />
      {at >= 0 && <p>{t('orgSafety.crashes.whole', said(at))}</p>}
      <Singly type="traffic_accident" until={found.until} />
    </Part>
  );
}

/** Of the area that was asked for: here the neighbours are in it, so the numbers are of the municipality's own answer. */
function Quakes({ data: { area } }: { data: Safety }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { slug, neighbours } = useOrg();
  const quakes = useSafety(slug, neighbours.length > 0 ? area : 'own').data?.earthquakes;
  if (!quakes) return null;
  return (
    <Part title={t('orgSafety.quakes.title')} lead={t('orgSafety.quakes.lead', { count: quakes.count, year: new Date(quakes.first).getUTCFullYear() })}>
      <h3>{t('orgSafety.quakes.strongest')}</h3>
      <ul className={css.lines}>
        {quakes.strongest.map((q) => (
          <li key={q.event_id}>
            <Link to={`/events/${q.event_id}`}>{formatLocalDay(q.ts, lang)}: {t('orgSafety.quakes.one', { m: q.magnitude != null ? formatNumber(q.magnitude, lang, 1) : '–' })}</Link>
          </li>
        ))}
      </ul>
    </Part>
  );
}
