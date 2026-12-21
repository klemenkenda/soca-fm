// The board of a situation room (D-088): Slovenia over the whole screen, live warnings and events as icons, and the
// municipalities with the most people at risk. Nobody touches it, so what has to be known is written beside each
// icon: no menu, no hover, no key; only the mark, the title and the way to the licences. Drawn without background
// tiles, so it needs no other site and owes no credit on the page itself. A red line comes up when something is wrong.
import { useMemo, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useAlerts, useBoardEvents, useExposure, useMapBase, useMe, type MapBase } from '../api/queries';
import { AlertIcon } from '../components/alerts/AlertIcon';
import { glyphOf, shapeOf } from '../components/alerts/kinds';
import css from '../components/board/board.module.css';
import {
  centreOf,
  FELT,
  GLYPHS,
  KIND_OF,
  place,
  together,
  within,
  type Kind,
  type Mark,
  type Risk,
} from '../components/board/marks';
import { roundPeople, START } from '../components/exposure/choice';
import { HEIGHT, inBox, pathOf, project, WIDTH } from '../components/overview/geo';
import { formatNumber, formatUnit } from '../format';
import { useNow } from '../hooks';
import { Mark as Logo } from '../shell/Shell';
import { useWatch } from '../shell/Wall';

const RISKS: Risk[] = ['flood', 'landslide', 'wildfire'];
/** So many municipalities a risk, those with the most people. */
const EACH = 5;
const TYPES = Object.keys(KIND_OF);
const HOUR = 3_600_000;
const units = (n: number) => `calc(var(--u) * ${n})`;

type Municipality = MapBase['municipalities'][number];

export function Board() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const problem = useWatch();
  const me = useMe();
  const base = useMapBase();
  const alerts = useAlerts(['hazard'], lang);
  const now = useNow();
  // by the quarter of an hour: the question stays the same for a while, and so does its answer in the cache
  const since = new Date(Math.floor((now - 24 * HOUR) / (HOUR / 4)) * (HOUR / 4)).toISOString();
  const events = useBoardEvents(TYPES, since);
  const flood = useExposure('flood', START.flood, 'municipality');
  const landslide = useExposure('landslide', START.landslide, 'municipality');
  const wildfire = useExposure('wildfire', START.wildfire, 'municipality');

  const municipalities = useMemo(
    () => new Map<number, Municipality>((base.data?.municipalities ?? []).map((m) => [m.entity_id, m])),
    [base.data],
  );
  const centres = useMemo(
    () => new Map([...municipalities].map(([id, m]) => [id, centreOf(m.geometry)])),
    [municipalities],
  );

  const open = useMemo(
    () =>
      (alerts.data?.items ?? [])
        .filter((a) => a.level !== 'info' && a.lon != null && a.lat != null && inBox(a.lon, a.lat))
        .sort((a, b) => Number(b.level === 'alarm') - Number(a.level === 'alarm')),
    [alerts.data],
  );
  /** municipality -> the highest level of an alert in it */
  const alarmed = useMemo(() => {
    const out = new Map<number, string>();
    for (const a of open) {
      const found = [...municipalities.values()].find((m) => within(a.lon!, a.lat!, m.geometry));
      if (found && !out.has(found.entity_id)) out.set(found.entity_id, a.level); // alarms come first
    }
    return out;
  }, [open, municipalities]);

  const live = useMemo(
    () =>
      together(
        (events.data?.items ?? []).flatMap((e) => {
          const kind = KIND_OF[e.type];
          if (!kind || (kind === 'quake' && (e.magnitude ?? 0) < FELT)) return [];
          // an incident known by its municipality only stands in the middle of it
          const at = e.lon != null && e.lat != null ? ([e.lon, e.lat] as const) : centres.get(e.entity_id ?? 0);
          if (!at || !inBox(at[0], at[1])) return [];
          const [x, y] = project(at[0], at[1]);
          return [{ id: `e${e.event_id}`, x, y, kind, magnitude: e.magnitude }];
        }),
      ),
    [events.data, centres],
  );

  const risks = useMemo(() => {
    const rows = { flood: flood.data?.items, landslide: landslide.data?.items, wildfire: wildfire.data?.items };
    const ranked = RISKS.map((risk) =>
      (rows[risk] ?? [])
        .filter((r) => (r.people ?? 0) > 0)
        .sort((a, b) => b.people! - a.people!)
        .slice(0, EACH),
    );
    // in turn, one of each risk, so that none takes the room of the others
    return Array.from({ length: EACH }, (_, i) =>
      RISKS.flatMap((risk, k) => {
        const row = ranked[k]![i];
        return row ? [{ id: `r${risk}-${row.municipality_id}`, risk, row }] : [];
      }),
    ).flat();
  }, [flood.data, landslide.data, wildfire.data]);

  const marks = useMemo(() => {
    const all: Mark[] = [
      ...open.map((a): Mark => {
        const [x, y] = project(a.lon!, a.lat!);
        const v = a.last_value;
        const value = v != null ? `${formatNumber(v, lang, v < 100 ? 1 : 0)} ${formatUnit(a.unit)}`.trim() : '';
        return { id: `a${a.alert_id}`, x, y, r: 17, rank: 'alert', lines: [a.place ?? a.title, value].filter(Boolean) };
      }),
      ...[...live]
        .sort((a, b) => b.n - a.n)
        .map((e): Mark => {
          const name =
            e.kind === 'quake'
              ? t('board.quake', { m: formatNumber(e.magnitude ?? 0, lang, 1) })
              : t(`board.kind.${e.kind}`);
          return { id: e.id, x: e.x, y: e.y, r: 11, rank: 'event', lines: [name] };
        }),
      ...risks.flatMap(({ id, risk, row }): Mark[] => {
        const centre = centres.get(row.municipality_id ?? 0);
        if (!centre) return [];
        const [x, y] = project(...centre);
        const people = roundPeople(row.people!);
        const line = t(`board.risk.${risk}`, { n: formatNumber(people, lang) });
        return [{ id, x, y, r: 13, rank: 'risk', lines: [row.municipality ?? '', line] }];
      }),
    ];
    return place(all, WIDTH, HEIGHT);
  }, [open, live, risks, centres, t, lang]);

  const riskOf = new Map(risks.map((r) => [r.id, r]));
  const eventOf = new Map(live.map((e) => [e.id, e]));
  const alertOf = new Map(open.map((a) => [`a${a.alert_id}`, a]));
  /** municipality -> the risk whose icon stands in it */
  const tint = new Map(
    marks.flatMap((m) => {
      const r = riskOf.get(m.id);
      return r ? [[r.row.municipality_id, r.risk] as const] : [];
    }),
  );

  const failed = [base, alerts, events, flood, landslide, wildfire].some((q) => q.isError);
  const line = problem ?? (failed ? t('board.incomplete') : me.data?.anonymous ? t('board.loggedOut') : null);

  return (
    <main className={css.board} style={{ '--ratio': WIDTH / HEIGHT } as CSSProperties}>
      <h1 className={css.title}>
        <Logo />
        {t('board.title')}
      </h1>
      {line && (
        <p className={css.banner} role="alert">
          {line}
        </p>
      )}
      <div className={css.map}>
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
          {base.data?.country && <path className={css.land} d={pathOf(base.data.country)} />}
          {base.data?.municipalities.map((m) => (
            <path
              key={m.entity_id}
              className={css.area}
              data-alert={alarmed.get(m.entity_id)}
              data-risk={tint.get(m.entity_id)}
              d={pathOf(m.geometry)}
            />
          ))}
          {base.data?.rivers.map((r) => (
            <path key={r.entity_id} className={css.river} d={pathOf(r.geometry)} />
          ))}
          {base.data?.country && <path className={css.edge} d={pathOf(base.data.country)} />}
        </svg>
        <ul className={css.marks} aria-label={t('board.title')}>
          {/* the least important first, so that a warning lies on top */}
          {[...marks].reverse().map((m) => {
            const event = eventOf.get(m.id);
            const alert = alertOf.get(m.id);
            return (
              <li
                key={m.id}
                className={css.mark}
                data-rank={m.rank}
                data-side={m.side ?? undefined}
                style={{ left: units(m.x), top: units(m.y), '--r': units(m.r) } as CSSProperties}
              >
                <span className={css.icon}>
                  {alert ? (
                    <AlertIcon shape={shapeOf(alert)} glyph={glyphOf(alert)} level={alert.level} />
                  ) : (
                    <Glyph of={event?.kind ?? riskOf.get(m.id)!.risk} />
                  )}
                  {event && event.n > 1 && <b className={css.count}>{formatNumber(event.n, lang)}</b>}
                </span>
                <span className={m.side ? css.name : css.hidden}>
                  {m.lines.map((l) => (
                    <span key={l}>{l}</span>
                  ))}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
      <Link to="/licences" className={css.licences}>
        {t('board.licences')}
      </Link>
    </main>
  );
}

function Glyph({ of }: { of: Kind | Risk }) {
  return (
    <span className={css.disc} data-of={of}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d={GLYPHS[of]} />
      </svg>
    </span>
  );
}
