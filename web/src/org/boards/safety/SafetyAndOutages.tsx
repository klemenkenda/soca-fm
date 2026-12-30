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
import org from '../../org.module.css';
import { meanOf, useSafety, useWatched, yearsOf, type Safety } from './data';
import css from './safety.module.css';
import './words';

const DAY = 86_400_000;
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
            <Attribution credits={data.attribution} />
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

function Ahead({ data }: { data: Safety }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { ids } = useOrg();
  const reader = useReader();
  const until = data.interventions?.until;
  // the same all day, or the list would be asked for anew with every tick of the clock
  const start = new Date(Math.floor(useNow() / DAY) * DAY - 30 * DAY).toISOString();
  const [now, coming, over] = [useWatched('now', ids, until), useWatched('coming', ids, until), useWatched('over', ids, until, start)];
  const lists = [['now', now], ['coming', coming], ['over', over]] as const; // prettier-ignore
  const { power_cuts: cuts, meteoalarm: warnings } = data.since;
  const credits = lists.flatMap(([, l]) => l.credits).filter((c, i, all) => all.findIndex((x) => x.source === c.source) === i);
  return (
    <Part title={t('orgSafety.ahead.title')}>
      {now.items?.length === 0 && coming.items?.length === 0 && <p className={org.quiet}>{t('orgSafety.ahead.none')}</p>}
      {lists.map(([phase, { items }]) =>
        !items || (items.length === 0 && phase !== 'over') ? null : (
          <div key={phase}>
            <h3>{t(`orgSafety.ahead.${phase}`)}</h3>
            {items.length === 0 && <p className={org.quiet}>{t('orgSafety.ahead.noneOver')}</p>}
            <ul className={css.lines}>
              {items.map((e) => <li key={e.event_id}>{lineOf(tell(e, reader))}</li>)}
            </ul>
          </div>
        ),
      )}
      {cuts && warnings && <p className={org.quiet}>{t('orgSafety.ahead.since', { cuts: formatLocalDay(cuts, lang), warnings: formatLocalDay(warnings, lang) })}</p>}
      <Attribution credits={credits} />
    </Part>
  ); // prettier-ignore
}

interface Column {
  key: string | number;
  label: string;
  value: number;
  /** The usual value, a line across the column. */
  usual?: number;
  /** Not whole yet. */
  part?: boolean;
}

function Columns({ columns, label, ends }: { columns: Column[]; label: string; ends: string[] }) {
  const top = Math.max(1, ...columns.flatMap((c) => [c.value, c.usual ?? 0]));
  return (
    <>
      <ul className={css.columns} aria-label={label}>
        {columns.map((c) => (
          <li key={c.key} title={c.label} data-part={c.part || undefined}>
            <span className={css.hidden}>{c.label}</span>
            <b style={{ height: `${(100 * c.value) / top}%` }} />
            {c.usual !== undefined && <i style={{ bottom: `${(100 * c.usual) / top}%` }} />}
          </li>
        ))}
      </ul>
      <p className={css.ends} aria-hidden="true">
        {ends.map((e) => <span key={e}>{e}</span>)}
      </p>
    </>
  ); // prettier-ignore
}

/** To the single events of the newest year that is counted, up to the last day of the count. */
function Singly({ type, until }: { type: string; until: string }) {
  const { t } = useTranslation();
  const year = until.slice(0, 4);
  return <p><Link to={`/events?type=${type}&from=${year}-01-01&to=${until}`}>{t('orgSafety.singly', { year })}</Link></p>;
}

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
  const mean = meanOf(calls, values);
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
        ends={[String(calls.years[0]), String(calls.years.at(-1))]}
        columns={calls.years.map((year, i) => {
          const part = !whole && i === calls.years.length - 1;
          return { key: year, value: values[i]!, part, label: t(part ? 'orgSafety.calls.part' : 'orgSafety.calls.year', { year, day, n: formatNumber(values[i]!, lang, 0) }) };
        })}
      />
      {mean !== null && calls.rate_years && <p>{t('orgSafety.calls.mean', { kind: t(`orgSafety.kinds.${kind}`), n: formatNumber(mean, lang, mean < 10 ? 1 : 0), from: calls.rate_years[0], to: calls.rate_years[1] })}</p>}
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
  const short = dateFormat(i18n.language, { month: 'short', year: 'numeric', timeZone: 'UTC' });
  return (
    <Part title={t('orgSafety.months.title')} lead={t('orgSafety.months.lead')}>
      <Columns
        label={t('orgSafety.months.title')}
        ends={[months[0]!, months.at(-1)!].map((m) => short.format(Date.parse(m.month)))}
        columns={months.map((m) => ({ key: m.month, value: m.n, usual: m.usual, label: t('orgSafety.months.of', { month: name.format(Date.parse(m.month)), n: m.n, usual: m.usual }) }))}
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
        ends={[String(found.years[0]), String(found.years.at(-1))]}
        columns={found.years.map((year, i) => ({ key: year, value: own.all[i]!, part: i === found.years.length - 1 && !found.until.endsWith('-12-31'), label: t('orgSafety.crashes.year', said(i)) }))}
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
            {formatLocalDay(q.ts, lang)}: {t('orgSafety.quakes.one', { m: q.magnitude != null ? formatNumber(q.magnitude, lang, 1) : '–' })}
          </li>
        ))}
      </ul>
    </Part>
  );
}
