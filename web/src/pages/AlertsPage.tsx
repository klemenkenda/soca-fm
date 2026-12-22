// The alerts: open and past, by class and level, newest first; each opens to what it is based on,
// and an operator acknowledges an open one with a note. Filters are in the address, to be shared.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router';

import { ApiError } from '../api/client';
import { useAcknowledge, useAlertAreas, useAlertList, useMe, useQuantities, type Alert, type AlertFilter } from '../api/queries';
import { hasRole } from '../auth';
import { AlertIcon } from '../components/alerts/AlertIcon';
import { AlertKey } from '../components/alerts/AlertKey';
import { Expected } from '../components/alerts/Expected';
import { OfficialList } from '../components/alerts/OfficialWarnings';
import { Incidents } from '../components/alerts/Incidents';
import { detailOf, glyphOf, lastMeasurement, shapeOf } from '../components/alerts/kinds';
import { Attribution } from '../components/Attribution';
import { Failed, Loading } from '../components/states';
import { formatInstant, formatNumber, formatUnit, plainCode } from '../format';
import { useNow } from '../hooks';
import css from './AlertsPage.module.css';
import page from './page.module.css';

const STATES = ['open', 'closed', 'all'] as const;
const LEVELS = ['any', 'warning', 'alarm'] as const;
const CLASSES = ['hazard', 'values', 'data', 'system'] as const;
/** From this many places of one quantity in one region the alerts are one line. */
const AREA_FROM = 3;
const RANK: Record<string, number> = { info: 0, warning: 1, alarm: 2 };

/** Alerts about one subject (a series above its first and its second high-water level) as one
 * incident, led by the highest level and then the highest threshold; the order of the list is kept. */
export function incidents(items: Alert[]): { lead: Alert; others: Alert[] }[] {
  const by = new Map<string, Alert[]>();
  for (const a of items) {
    const key = `${a.subject}|${a.state === 'closed' ? `closed${a.alert_id}` : 'open'}`;
    by.set(key, [...(by.get(key) ?? []), a]);
  }
  return [...by.values()].map((group) => {
    const sorted = [...group].sort(
      (x, y) => (RANK[y.level] ?? 0) - (RANK[x.level] ?? 0) || (y.threshold ?? 0) - (x.threshold ?? 0),
    );
    return { lead: sorted[0]!, others: sorted.slice(1) };
  });
}

export function AlertsPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const me = useMe();
  const operator = hasRole(me.data, 'operator');
  const quantities = useQuantities(lang);
  const [params, setParams] = useSearchParams();
  const state = (STATES as readonly string[]).includes(params.get('state') ?? '')
    ? (params.get('state') as AlertFilter['state'])
    : 'open';
  const level = (LEVELS as readonly string[]).includes(params.get('level') ?? '') ? params.get('level')! : 'any';
  // others than operators see the hazards only: the API refuses them the rest
  // an operator is shown at first also what looks wrong, but not every sensor that is silent
  const asked = (params.get('class') ?? 'hazard,values').split(',').filter((c) => (CLASSES as readonly string[]).includes(c));
  const classes = (operator ? asked : ['hazard']) as AlertFilter['classes'];
  const quantity = params.get('quantity') ?? '';
  const list = useAlertList(
    {
      state,
      classes: classes.length ? classes : ['hazard'],
      min_level: level === 'any' ? undefined : (level as 'warning' | 'alarm'),
    },
    lang,
  );
  const [opened, setOpened] = useState<number | null>(null);
  const [openArea, setOpenArea] = useState<string | null>(null);
  const areas = useAlertAreas(
    level === 'any' ? undefined : (level as 'warning' | 'alarm'),
    lang,
    state === 'open' && classes.includes('hazard'),
  );
  // the silence of a sensor grows while the page is open
  const now = useNow();

  const set = (key: string, value: string | null) =>
    setParams(
      (before) => {
        const p = new URLSearchParams(before);
        if (value == null) p.delete(key);
        else p.set(key, value);
        return p;
      },
      { replace: true },
    );
  const toggleClass = (c: string) => {
    const next = classes.includes(c as never) ? classes.filter((x) => x !== c) : [...classes, c];
    set('class', next.length ? next.join(',') : 'hazard');
  };

  // what has no level and no quantity is left out when one is asked for
  const beside = level !== 'alarm' && !quantity && classes.includes('hazard');

  const all = list.data?.pages.flatMap((p) => p.items) ?? [];
  const items = quantity ? all.filter((a) => a.quantity === quantity) : all;
  // a storm over many stations is one line for its region; its alerts are inside, not in the list as well
  const storms =
    state === 'open' && classes.includes('hazard')
      ? (areas.data?.items ?? []).filter(
          (g) => g.area && g.places >= AREA_FROM && (!quantity || g.quantity === quantity),
        )
      : [];
  const within = new Set(storms.flatMap((g) => g.alerts.map((a) => a.alert_id)));
  const groups = incidents(items.filter((a) => !within.has(a.alert_id)));
  const row = ({ lead: a, others }: { lead: Alert; others: Alert[] }) => (
    <AlertRow
      key={a.alert_id}
      alert={a}
      others={others}
      open={opened === a.alert_id}
      onToggle={() => setOpened((o) => (o === a.alert_id ? null : a.alert_id))}
      operator={operator}
      quantity={a.quantity ? nameOf(a.quantity) : null}
      now={now}
    />
  );
  const present = [...new Set(all.map((a) => a.quantity).filter((q): q is string => !!q))];
  const credits = new Map(list.data?.pages.flatMap((p) => p.attribution ?? []).map((c) => [c.source, c]) ?? []);
  const nameOf = (code: string) => quantities.data?.get(code)?.name ?? plainCode(code);

  return (
    <>
      <h1>{t('alertsPage.title')}</h1>
      <p className={page.lead}>{t(operator ? 'alertsPage.leadOperator' : 'alertsPage.lead')}</p>

      <div className={css.filters}>
        <div className={css.segment} role="group" aria-label={t('alertsPage.state')}>
          {STATES.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={state === s}
              onClick={() => set('state', s === 'open' ? null : s)}
            >
              {t(`alertsPage.states.${s}`)}
            </button>
          ))}
        </div>
        <div className={css.segment} role="group" aria-label={t('alertsPage.level')}>
          {LEVELS.map((l) => (
            <button
              key={l}
              type="button"
              aria-pressed={level === l}
              onClick={() => set('level', l === 'any' ? null : l)}
            >
              {t(`alertsPage.levels.${l}`)}
            </button>
          ))}
        </div>
        {operator && (
          <div className={css.segment} role="group" aria-label={t('alertsPage.class')}>
            {CLASSES.map((c) => (
              <button key={c} type="button" aria-pressed={classes.includes(c)} onClick={() => toggleClass(c)}>
                {t(`alertsPage.classes.${c}`)}
              </button>
            ))}
          </div>
        )}
        {present.length > 1 && (
          <label className={css.select}>
            <span>{t('alertsPage.quantity')}</span>
            <select value={quantity} onChange={(e) => set('quantity', e.target.value || null)}>
              <option value="">{t('alertsPage.anyQuantity')}</option>
              {present.map((q) => (
                <option key={q} value={q}>
                  {nameOf(q)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {state !== 'closed' && beside && (
        <div className={css.pair}>
          <section className={css.card} aria-labelledby="official-title">
            <h2 id="official-title">{t('official.title')}</h2>
            <OfficialList />
          </section>
          {state === 'open' && (
            <section className={css.card} data-expected="">
              <Expected most={30} />
            </section>
          )}
        </div>
      )}

      <section className={css.card} aria-labelledby="rules-title">
      <h2 id="rules-title">{t('alertsPage.ours')}</h2>
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <Failed onRetry={() => void list.refetch()} />
      ) : items.length === 0 && storms.length === 0 ? (
        <p className={page.hint}>{t(state === 'open' ? 'alerts.none' : 'alertsPage.none')}</p>
      ) : (
        <>
          <p className={css.count}>
            {t('alertsPage.count', { count: items.length, n: formatNumber(items.length, lang) })}
          </p>
          <AlertKey all={operator} />
          <ul className={css.list}>
            {storms.map((g) => {
              const key = `${g.quantity}|${g.area_id}`;
              const open = openArea === key;
              const first = g.alerts.find((a) => a.level === g.level) ?? g.alerts[0]!;
              return (
                <li key={key} className={css.item} data-state="open">
                  <button
                    type="button"
                    className={css.head}
                    aria-expanded={open}
                    onClick={() => setOpenArea(open ? null : key)}
                  >
                    <AlertIcon shape={shapeOf(first)} glyph={glyphOf(first)} level={g.level} size={30} />
                    <span className={css.what}>
                      <b>
                        {g.area}: {g.quantity_name ?? (g.quantity ? nameOf(g.quantity) : '')}
                      </b>
                      <small>
                        {t(`chart.level.${g.level}`)}, {t('alertsPage.places', { count: g.places })}
                      </small>
                    </span>
                    <span className={css.when}>
                      <span className={css.status} data-state="open">
                        {t('alertsPage.status.open')}
                      </span>
                      <small>{formatInstant(g.opened_at, lang)}</small>
                    </span>
                  </button>
                  {open && <ul className={css.inside}>{incidents(g.alerts).map(row)}</ul>}
                </li>
              );
            })}
            {groups.map(row)}
          </ul>
          {list.hasNextPage && (
            <button
              type="button"
              className={`${page.button} ${page.more}`}
              disabled={list.isFetchingNextPage}
              onClick={() => void list.fetchNextPage()}
            >
              {t('list.more')}
            </button>
          )}
          <Attribution credits={[...credits.values()]} />
        </>
      )}
      </section>
      {state !== 'closed' && beside && (
        <div className={css.card}>
          <Incidents />
        </div>
      )}
    </>
  );
}

function AlertRow({
  alert: a,
  others,
  open,
  onToggle,
  operator,
  quantity,
  now,
}: {
  alert: Alert;
  others: Alert[];
  open: boolean;
  onToggle: () => void;
  operator: boolean;
  quantity: string | null;
  now: number;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const unit = formatUnit(a.unit);
  const value = (v: number | null | undefined) =>
    v == null ? '' : `${formatNumber(v, lang, 3)}${unit ? ` ${unit}` : ''}`;
  const last = lastMeasurement(a);
  const status = a.state === 'closed' ? 'closed' : a.acknowledged_at ? 'acknowledged' : 'open';
  return (
    <li className={css.item} data-state={status}>
      <button type="button" className={css.head} aria-expanded={open} onClick={onToggle}>
        <AlertIcon shape={shapeOf(a)} glyph={glyphOf(a)} level={a.level} size={30} />
        <span className={css.what}>
          <b>{a.title}</b>
          <small>
            {t(`chart.level.${a.level}`)}, {detailOf(a, t, lang, now)}
            {others.length > 0 && `; ${t('alertsPage.alsoOpen', { count: others.length })}`}
          </small>
        </span>
        <span className={css.when}>
          <span className={css.status} data-state={status}>
            {t(`alertsPage.status.${status}`)}
          </span>
          <small>{formatInstant(a.opened_at, lang)}</small>
        </span>
      </button>
      {open && (
        <div className={css.body}>
          {a.text && !last && <p>{a.text}</p>}
          {others.length > 0 && (
            <ul className={css.others} aria-label={t('alertsPage.sameIncident')}>
              {others.map((o) => (
                <li key={o.alert_id}>
                  <AlertIcon shape={shapeOf(o)} glyph={glyphOf(o)} level={o.level} size={20} />
                  {o.title}, {t(`chart.level.${o.level}`)}, {formatInstant(o.opened_at, lang)}
                  {operator && o.state === 'open' && !o.acknowledged_at && <Acknowledge id={o.alert_id} compact />}
                </li>
              ))}
            </ul>
          )}
          <dl className={page.facts}>
            <dt>{t('alertsPage.opened')}</dt>
            <dd>{formatInstant(a.opened_at, lang)}</dd>
            {a.closed_at && (
              <>
                <dt>{t('alertsPage.closed')}</dt>
                <dd>{formatInstant(a.closed_at, lang)}</dd>
              </>
            )}
            {a.acknowledged_at && (
              <>
                <dt>{t('alertsPage.acknowledged')}</dt>
                <dd>{formatInstant(a.acknowledged_at, lang)}</dd>
              </>
            )}
            {last && (
              <>
                <dt>{t('alertsPage.lastMeasurement')}</dt>
                <dd>{formatInstant(last, lang)}</dd>
              </>
            )}
            {/* only a threshold's peak is a measurement: the other rules count hours, shares or repeats */}
            {a.class === 'hazard' && a.peak_value != null && (
              <>
                <dt>{t('alertsPage.peak')}</dt>
                <dd>
                  {value(a.peak_value)}
                  {a.peak_ts && `, ${formatInstant(a.peak_ts, lang)}`}
                </dd>
              </>
            )}
            {quantity && (
              <>
                <dt>{t('series.quantity')}</dt>
                <dd>{quantity}</dd>
              </>
            )}
            {a.basis && (
              <>
                <dt>{t('alertsPage.basis')}</dt>
                <dd>
                  {a.basis_url && /^https?:\/\//i.test(a.basis_url) ? (
                    <a href={a.basis_url} target="_blank" rel="noreferrer noopener">
                      {a.basis}
                    </a>
                  ) : (
                    a.basis
                  )}
                </dd>
              </>
            )}
          </dl>
          <p className={css.links}>
            {a.series_id != null && <Link to={`/series/${a.series_id}`}>{t('alertsPage.series')}</Link>}
            {a.entity_id != null && <Link to={`/map?place=${a.entity_id}`}>{t('explore.onMap')}</Link>}
            {a.class === 'hazard' && <a href={`/api/v1/cap/${a.alert_id}`}>{t('alertsPage.cap')}</a>}
          </p>
          {operator && status === 'open' && <Acknowledge id={a.alert_id} />}
        </div>
      )}
    </li>
  );
}

function Acknowledge({ id, compact = false }: { id: number; compact?: boolean }) {
  const { t } = useTranslation();
  const ack = useAcknowledge();
  const [note, setNote] = useState('');
  const refused = ack.error instanceof ApiError && ack.error.status === 403;
  return (
    <form
      className={compact ? css.ackCompact : css.ack}
      onSubmit={(e) => {
        e.preventDefault();
        ack.mutate({ id, note: note.trim() });
      }}
    >
      <label>
        <span>{t('alertsPage.note')}</span>
        <textarea value={note} maxLength={500} rows={2} onChange={(e) => setNote(e.target.value)} />
      </label>
      <button type="submit" className={page.button} disabled={ack.isPending}>
        {t('alertsPage.acknowledge')}
      </button>
      {ack.isError && (
        <p role="alert" className={css.error}>
          {refused ? t('alertsPage.refused') : t('state.failed')}
        </p>
      )}
    </form>
  );
}
