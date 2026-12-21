// The first page: is everything all right. One tile a part, with a green, orange or red mark; what is
// behind it opens beside the tiles, and from there the full pages.
import { useEffect, useRef, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router';

import {
  useAlerts,
  useExpected,
  useForecastGroups,
  useMe,
  useStatus,
  type State,
  type Status,
  type StatusPart,
} from '../api/queries';
import { hasRole } from '../auth';
import { OpsTabs } from '../components/ops/parts';
import { AlertList } from '../components/alerts/AlertList';
import { OfficialWarnings } from '../components/alerts/OfficialWarnings';
import { useOfficial } from '../components/alerts/useOfficial';
import { Expected } from '../components/alerts/Expected';
import { glyphOf, HAZARDS } from '../components/alerts/kinds';
import { FAMILIES, familyOf } from '../components/catalogue/fields';
import { Failed, Loading } from '../components/states';
import { StateIcon } from '../components/status/StateIcon';
import css from '../components/status/status.module.css';
import { formatAge, formatCompact, formatDuration, formatTime } from '../format';
import { useNow } from '../hooks';
import { GroupFacts } from './ForecastsPage';

interface Tile {
  /** `system.loader`: what the address keeps while its details are open. */
  id: string;
  name: string;
  state: State;
  /** One short line; a tile that is well has none. */
  note?: string;
  details: ReactNode;
}

const ORDER: State[] = ['ok', 'off', 'unknown', 'warning', 'critical'];
const worst = (states: State[]): State =>
  states.reduce<State>((a, b) => (ORDER.indexOf(b) > ORDER.indexOf(a) ? b : a), states[0] ?? 'unknown');
const isBad = (state: State) => state === 'warning' || state === 'critical';

/** Where a part of the system has a page of its own; `ops` pages are for operators. */
const PAGE_OF: Record<string, string> = {
  loader: '/ops/loader',
  files: '/ops/loader',
  registry: '/catalogue',
  database: '/ops/machines',
  averages: '/ops/machines',
  compression: '/ops/machines',
  downloads: '/ops/jobs',
  lake: '/ops/jobs',
  rules: '/alerts',
  messages: '/ops/jobs',
  forecast: '/forecasts',
  events: '/map',
  scenarios: '/scenarios',
  site: '/ops/processes',
  api: '/ops/processes',
  scheduler: '/ops/jobs',
  server: '/ops/machines',
  backup: '/ops/jobs',
  peer: '/ops/machines',
  other: '/ops/jobs',
};
const STAGES = ['store', 'compute', 'serve'] as const;

export function StatusPage() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const status = useStatus();
  const me = useMe();
  const operator = hasRole(me.data, 'operator');
  const expected = useExpected(lang);
  const official = useOfficial();
  const alerts = useAlerts(operator ? ['hazard', 'data', 'system'] : ['hazard'], lang);
  const [params, setParams] = useSearchParams();
  const open = params.get('open');
  const show = (id: string | null) => {
    const next = new URLSearchParams(params);
    if (id) next.set('open', id);
    else next.delete('open');
    setParams(next, { replace: true });
  };

  if (status.isPending) return <Loading />;
  if (status.isError)
    return (
      <>
        <OpsTabs />
        <header className={css.head}>
          <StateIcon state="critical" size={40} />
          <h1>{t('status.silent')}</h1>
        </header>
        <Failed onRetry={() => void status.refetch()} />
      </>
    );

  const data = status.data;
  const problem = (parts: StatusPart[]) => {
    const bad = parts.find((p) => p.state === 'critical') ?? parts.find((p) => p.state === 'warning');
    return bad && t(`status.reason.${bad.reason}`, { defaultValue: t(`status.state.${bad.state}`) });
  };

  const system: (Tile & { stage: string })[] = data.components.map((c) => {
    const page = PAGE_OF[c.id];
    const allowed = page && (!page.startsWith('/ops') || operator);
    return {
      stage: c.stage,
      id: `system.${c.id}`,
      name: t(`status.component.${c.id}`),
      state: c.state,
      note: problem(c.parts),
      details: (
        <>
          <p className={css.about}>
            {t(`status.about.${c.id}`)}
            {c.count ? ` ${t(`status.count.${c.id}`, { count: c.count })}` : ''}
          </p>
          <Parts
            parts={c.parts}
            nameOf={(p) =>
              t(`status.part.${p.id}`, { defaultValue: data.sources.find((s) => s.name === p.id)?.title ?? p.id })
            }
          />
          {allowed && (
            <p className={css.link}>
              <Link to={page}>{t('status.openPage')}</Link>
            </p>
          )}
        </>
      ),
    };
  });

  const feeds: Tile[] = data.feeds.map((f) => ({
    id: `feed.${f.id}`,
    name: f.title,
    state: f.state,
    note: problem([f]),
    details: (
      <>
        {f.only_now && <p className={css.about}>{t('status.onlyNow')}</p>}
        <Parts parts={[f]} nameOf={() => t('status.collection')} />
        <p className={css.link}>
          <Link to={`/catalogue/sources/${encodeURIComponent(f.source)}`}>{t('status.openSource')}</Link>
        </p>
      </>
    ),
  }));

  const sources: Tile[] = FAMILIES.flatMap((family) => {
    const items = data.sources.filter((s) => familyOf(s.domain) === family);
    if (items.length === 0) return [];
    const bad = items.filter((s) => isBad(s.state)).length;
    // an archive that rests does not make its field grey while something of it is live
    const awake = items.filter((s) => s.state !== 'off').map((s) => s.state);
    return {
      id: `sources.${family}`,
      name: t(`status.family.${family}`),
      state: awake.length > 0 ? worst(awake) : 'off',
      note: bad > 0 ? t('status.sourcesBad', { count: bad, all: items.length }) : undefined,
      details: <Sources items={items} />,
    };
  });

  const openAlerts = alerts.data?.items ?? [];
  const hazards = openAlerts.filter((a) => a.class === 'hazard');
  const levelOf = (items: typeof openAlerts): State =>
    !alerts.data
      ? 'unknown'
      : items.some((a) => a.level === 'alarm')
        ? 'critical'
        : items.length > 0
          ? 'warning'
          : 'ok';
  // what ARSO says comes first
  const said: Tile[] = [
    {
      id: 'now.official',
      name: t('official.title'),
      state: official.query.isError
        ? 'unknown'
        : official.groups.some(([o]) => o!.severity === 3)
          ? 'critical'
          : official.groups.length > 0
            ? 'warning'
            : 'ok',
      note: official.groups.length > 0 ? t('official.count', { count: official.groups.length }) : undefined,
      details: official.groups.length > 0 ? <OfficialWarnings /> : <p className={css.about}>{t('official.none')}</p>,
    },
  ];
  const nature: Tile[] = HAZARDS.flatMap((kind) => {
    const items = hazards.filter((a) => glyphOf(a) === kind);
    if (kind === 'other' && items.length === 0) return [];
    return {
      id: `now.${kind}`,
      name: t(`status.nature.${kind}`),
      state: levelOf(items),
      note: items.length > 0 ? t('alerts.count', { count: items.length, n: items.length }) : undefined,
      details: (
        <>
          {items.length > 0 ? <AlertList items={items} /> : <p className={css.about}>{t('alerts.none')}</p>}
          <p className={css.link}>
            <Link to="/alerts">{t('status.openAlerts')}</Link>
          </p>
        </>
      ),
    };
  });

  // what the rules found wrong with sensors and sources is for operators
  const faults: Tile[] = !operator
    ? []
    : (['data', 'system'] as const).map((kind) => {
        const items = openAlerts.filter((a) => a.class === kind);
        return {
          id: `alerts.${kind}`,
          name: t(`status.alerts.${kind}`),
          state: levelOf(items),
          note: items.length > 0 ? t('alerts.count', { count: items.length, n: items.length }) : undefined,
          details: (
            <>
              <p className={css.about}>{t(`status.aboutAlerts.${kind}`)}</p>
              <AlertList items={items.slice(0, 30)} />
              <p className={css.link}>
                <Link to="/alerts">{t('status.openAlerts')}</Link>
              </p>
            </>
          ),
        };
      });

  // a group is orange when its computing is late, and when it expects a threshold to be passed
  const forecasts: Tile[] = data.forecasts.map((f) => {
    const n = expected.data?.items.filter((a) => a.expected?.group === f.id).length ?? 0;
    return {
      id: `forecast.${f.id}`,
      name: t(`forecasts.group.${f.id}`, { defaultValue: f.id }),
      state: f.state === 'ok' && n > 0 ? 'warning' : f.state,
      note: problem([f]) ?? (n > 0 ? t('expected.count', { count: n }) : undefined),
      details: <ForecastDetails part={f} />,
    };
  });

  const groups: { id: string; tiles: Tile[]; more?: string }[] = [
    { id: 'now', tiles: [...said, ...nature] },
    { id: 'forecasts', tiles: forecasts },
    ...STAGES.map((stage) => ({
      id: stage,
      tiles: [...system.filter((c) => c.stage === stage), ...(stage === 'compute' ? faults : [])],
    })),
    {
      id: 'feeds',
      tiles: feeds,
      more: data.feeds_hidden > 0 ? t('status.feedsHidden', { count: data.feeds_hidden }) : undefined,
    },
    { id: 'sources', tiles: sources },
  ];
  // the headline is about the system: high water is not a fault of it
  const bad = [...system, ...data.forecasts, ...feeds].filter((x) => isBad(x.state));
  const overall: State = bad.length > 0 ? worst(bad.map((x) => x.state)) : 'ok';
  const chosen = groups.flatMap((g) => g.tiles).find((x) => x.id === open);

  return (
    <>
      <OpsTabs />
      <header className={css.head}>
        <StateIcon state={overall} size={40} />
        <div>
          <h1>{bad.length === 0 ? t('status.allWell') : t('status.attention', { count: bad.length })}</h1>
          <p>{t('status.asOf', { time: formatTime(data.time, lang) })}</p>
        </div>
      </header>
      {groups.map((g) =>
        g.tiles.length === 0 && !g.more ? null : (
          <section key={g.id} className={css.group} aria-labelledby={`status-${g.id}`}>
            <h2 id={`status-${g.id}`}>{t(`status.group.${g.id}`)}</h2>
            <ul className={css.tiles}>
              {g.tiles.map((x) => (
                <li key={x.id}>
                  <button
                    type="button"
                    className={css.tile}
                    data-state={x.state}
                    aria-expanded={open === x.id}
                    onClick={() => show(open === x.id ? null : x.id)}
                  >
                    <StateIcon state={x.state} />
                    <span>
                      <span className={css.name}>{x.name}</span>
                      {x.note && <span className={css.note}>{x.note}</span>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            {g.more && <p className={css.more}>{g.more}</p>}
          </section>
        ),
      )}
      <p className={css.more}>
        <Link to="/licences">{t('licences.title')}</Link>
      </p>
      {chosen && <Panel key={chosen.id} tile={chosen} onClose={() => show(null)} />}
    </>
  );
}

function Panel({ tile, onClose }: { tile: Tile; onClose: () => void }) {
  const { t } = useTranslation();
  const button = useRef<HTMLButtonElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    const from = document.activeElement as HTMLElement | null;
    button.current?.focus();
    const escape = (event: KeyboardEvent) => event.key === 'Escape' && close.current();
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('keydown', escape);
      from?.focus?.();
    };
  }, []);
  return (
    <aside className={css.panel} aria-label={tile.name}>
      <div className={css.panelHead}>
        <StateIcon state={tile.state} size={28} />
        <h2>{tile.name}</h2>
        <button ref={button} type="button" className={css.close} onClick={onClose} aria-label={t('status.close')}>
          <span aria-hidden="true">×</span>
        </button>
      </div>
      {tile.details}
    </aside>
  );
}

function Parts({ parts, nameOf }: { parts: StatusPart[]; nameOf: (part: StatusPart) => string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  if (parts.length === 0) return null;
  return (
    <ul className={css.parts}>
      {parts.map((p) => (
        <li key={p.id}>
          <StateIcon state={p.state} size={20} />
          <div>
            <b>{nameOf(p)}</b>
            {p.state !== 'ok' && (
              <span>
                {t(`status.reason.${p.reason}`, { defaultValue: t(`status.state.${p.state}`) })}
                {p.since && ` (${t('status.since', { time: formatTime(p.since, lang) })})`}
              </span>
            )}
            {p.last && (
              <span title={formatTime(p.last, lang)}>
                {t('status.last', { ago: formatAge((now - Date.parse(p.last)) / 1000, lang) })}
              </span>
            )}
            {p.every_s != null && <span>{t('status.every', { period: formatDuration(p.every_s, lang) })}</span>}
            {p.detail && <span className={css.detail}>{p.detail}</span>}
          </div>
        </li>
      ))}
    </ul>
  );
}

function ForecastDetails({ part }: { part: StatusPart }) {
  const { t } = useTranslation();
  const groups = useForecastGroups();
  const group = groups.data?.items.find((g) => g.id === part.id);
  return (
    <>
      <Parts parts={[part]} nameOf={() => t('status.part.forecast')} />
      <Expected group={part.id} />
      {group && <GroupFacts group={group} />}
      <p className={css.link}>
        <Link to={`/forecasts?group=${encodeURIComponent(part.id)}`}>{t('status.openForecasts')}</Link>
      </p>
    </>
  );
}

function Sources({ items }: { items: Status['sources'] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const sorted = [...items].sort(
    (a, b) => Number(isBad(b.state)) - Number(isBad(a.state)) || Number(b.live) - Number(a.live),
  );
  return (
    <>
      <p className={css.about}>{t('status.aboutSources')}</p>
      <ul className={css.parts}>
        {sorted.map((s) => (
          <li key={s.name}>
            <StateIcon state={s.state} size={20} />
            <div>
              <b>
                <Link to={`/catalogue/sources/${encodeURIComponent(s.name)}`}>{s.title}</Link>
              </b>
              <span>
                {t(s.live ? 'status.live' : 'status.archive')}
                {s.n_obs > 0 && `, ${t('status.values', { n: formatCompact(s.n_obs, lang) })}`}
              </span>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
