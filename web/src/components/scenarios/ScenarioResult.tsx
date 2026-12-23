// What a finished run says: the totals, always with their limits, then the map, the municipalities and the facilities.
import { lazy, Suspense, useMemo, useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useMapBase } from '../../api/queries';
import {
  isExposure,
  useScenarioResults,
  useScenarioShapes,
  useScenarioTypes,
  type ResultRow,
  type ScenarioResults,
  type ScenarioRun,
} from '../../api/scenarios';
import { formatNumber, formatTime, plainCode } from '../../format';
import page from '../../pages/page.module.css';
import { Attribution } from '../Attribution';
import { lookOf } from '../map/entityKinds';
import { PEOPLE, sequential } from '../overview/geo';
import { Answer, Failed, Loading } from '../states';
import type { Facility, Shape } from './ScenarioMap';
import { Total } from './Total';
import css from './scenarios.module.css';
import { told } from './told';

const ScenarioMap = lazy(() => import('./ScenarioMap'));

type Summary = NonNullable<ScenarioRun['summary']>;

/** The limits, always beside the numbers and never folded away. */
export function Limits({ summary }: { summary: Summary }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const speeds = Object.entries((summary.inputs.speeds_kmh ?? {}) as Record<string, number>);
  return (
    <section className={css.limits} aria-label={t('scenario.limits')}>
      <h3>{t('scenario.limits')}</h3>
      <ul>
        {summary.experimental && <li>{t('scenario.experimental')}</li>}
        {summary.limits.map((l) => (
          <li key={l.code}>{lang === 'sl' ? l.sl : l.en}</li>
        ))}
        {summary.excluded.map((x) => (
          <li key={`${x.code}-${x.type ?? ''}`}>
            {t(`scenario.excluded.${x.code}`, {
              n: formatNumber(x.n, lang),
              type: x.type ? t(`entityType.${x.type}`, { defaultValue: plainCode(x.type) }) : '',
              defaultValue: `${plainCode(x.code)}: ${x.n}`,
            })}
          </li>
        ))}
        {speeds.length > 0 && (
          <li>
            {t('scenario.speeds', {
              list: speeds.map(([road, v]) => `${t(`scenario.road.${road}`, { defaultValue: road })} ${v}`).join(', '),
            })}
          </li>
        )}
      </ul>
    </section>
  );
}

/** The look of a total: its colour and icon. */
const LOOKS: Record<string, [string, string]> = {
  people_in_area: ['var(--cat-2)', 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6M16 4.500a3.2 3.2 0 0 1 0 6M18 14.500c2.2.8 3.5 2.8 3.5 5.5'],
  people_65_plus_in_area: ['var(--cat-5)', 'M11 7a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM11 9.500c-2.5 0-3.5 1.7-3.5 4V22M11 9.500c1.8 0 2.7 1 3.2 2.500l2.8 1.500M12 14v8M18.5 12.500V22'],
  buildings_in_area: ['var(--cat-7)', 'M4 21V8l7-4v17M11 21V10h9v11M2.5 21h19M7 11v.1M7 15v.1M15 14h1.500M15 17.500h1.5'],
  assets_in_area: ['var(--accent)', 'M12 3 4 6v6c0 4.5 3.3 7.5 8 9 4.7-1.5 8-4.5 8-9V6ZM12 8.500v7M8.5 12h7'],
  road_km_in_area: ['var(--field-other)', 'M7 21 10 3M17 21 14 3M12 5v2.500M12 11v2.500M12 17v2.5'],
};

export function Totals({ summary }: { summary: Summary }) {
  const { i18n } = useTranslation();
  const types = useScenarioTypes(i18n.language);
  return (
    <dl className={css.tiles}>
      {summary.headline.map((x) => (
        <div key={x.indicator} style={{ '--tone': LOOKS[x.indicator]?.[0] ?? 'var(--field-other)' } as CSSProperties}>
          {LOOKS[x.indicator] && (
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d={LOOKS[x.indicator]![1]} />
            </svg>
          )}
          <dt>{types.data?.indicators.get(x.indicator)?.name ?? plainCode(x.indicator)}</dt>
          <dd>
            <Total total={x} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

interface Place {
  id: number;
  name: string;
  /** by indicator: the sum of its rows; null where a number may not be told */
  values: Map<string, { value: number | null; below: number | null }>;
}

const COLUMNS = ['people_in_area', 'people_65_plus_in_area', 'buildings_in_area', 'road_km_in_area'];

function placesOf(rows: ResultRow[]): Place[] {
  const found = new Map<number, Place>();
  for (const r of rows) {
    if (r.entity_id == null || !COLUMNS.includes(r.indicator)) continue;
    let place = found.get(r.entity_id);
    if (!place) found.set(r.entity_id, (place = { id: r.entity_id, name: r.entity ?? '', values: new Map() }));
    const before = place.values.get(r.indicator);
    place.values.set(r.indicator, {
      value: r.value == null || before?.value === null ? null : (before?.value ?? 0) + r.value,
      below: r.below ?? before?.below ?? null,
    });
  }
  const people = (p: Place) => p.values.get('people_in_area')?.value ?? 0;
  return [...found.values()].sort((a, b) => people(b) - people(a) || a.name.localeCompare(b.name));
}

/** The whole country has thousands of bridges: the list begins with this many. */
const FIRST = 100;

function Details({ results }: { results: ScenarioResults }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const run = results.run;
  const types = useScenarioTypes(lang);
  const base = useMapBase();
  const shapes = useScenarioShapes(run.scenario_run_id);
  const places = useMemo(() => placesOf(results.items), [results.items]);
  const assets = useMemo(() => results.items.filter((r) => r.indicator === 'assets_in_area'), [results.items]);
  const [whole, setWhole] = useState(false);
  const typeOf = (r: ResultRow) => {
    const type = String(r.attrs.type ?? '');
    return t(`entityType.${type}`, { defaultValue: plainCode(type) });
  };

  const people = useMemo(
    () =>
      places.flatMap((p) => (p.values.get('people_in_area')?.value ? [p.values.get('people_in_area')!.value!] : [])),
    [places],
  );
  const most = Math.max(0, ...people);
  const classes = useMemo(() => sequential(people, PEOPLE), [people]);
  const areas = useMemo(
    () =>
      new Map(
        places.map((p) => {
          const n = p.values.get('people_in_area');
          return [
            p.id,
            {
              colour: n?.value ? classes.colours[classes.classOf(n.value)]! : 'var(--chip)',
              tip: [p.name, `${t('scenario.residents')}: ${told(n, 'persons', lang, t)}`],
            },
          ];
        }),
      ),
    [places, classes, t, lang],
  );
  const [outline, facilities] = useMemo(() => {
    const rows = new Map(assets.map((r) => [r.entity_id, r]));
    const seen: Facility[] = [];
    let drawn: Shape | null = null;
    for (const f of shapes.data ?? []) {
      if (!f.geometry) continue;
      if (f.properties.indicator === 'footprint_km2') drawn = f.geometry;
      const row = f.properties.indicator === 'assets_in_area' ? rows.get(f.properties.entity_id) : undefined;
      if (!row || f.properties.entity_id == null) continue;
      const type = String(row.attrs.type ?? '');
      const inside = row.attrs.inside !== false;
      seen.push({
        id: f.properties.entity_id,
        shape: f.geometry,
        inside,
        tip: [
          row.entity ?? '',
          t(`entityType.${type}`, { defaultValue: plainCode(type) }),
          ...(inside ? [] : [t('scenario.near')]),
        ],
      });
    }
    return [drawn, seen] as const;
  }, [shapes.data, assets, t]);
  const spec = run.summary?.assumptions;
  const footprint = spec && isExposure(spec) ? spec.footprint : null;
  const zone = footprint?.kind === 'zone' ? footprint.scenario : null;
  const file = `/api/v1/scenario-runs/${run.scenario_run_id}/results?lang=${lang === 'sl' ? 'sl' : 'en'}&format=`;

  return (
    <>
      <section className={page.section}>
        <h2>{t('scenario.map')}</h2>
        <Suspense fallback={<Loading />}>
          <ScenarioMap
            base={base.data}
            areas={areas}
            zone={zone}
            outline={outline}
            facilities={facilities}
            label={t('scenario.map')}
          />
        </Suspense>
        {shapes.isError && <Failed message={t('scenario.noShapes')} onRetry={() => void shapes.refetch()} />}
        <ul className={css.legend} aria-label={t('overview.legend')}>
          <li>{t('scenario.residents')}</li>
          {people.length > 0 &&
            classes.colours.map((colour, i) => {
              const e = classes.edges;
              const n = (v: number) => formatNumber(v, lang, 0);
              return (
                <li key={colour}>
                  <span className={css.swatch} style={{ background: colour }} aria-hidden="true" />
                  {e.length === 0
                    ? t('overview.all')
                    : i === 0
                      ? t('overview.below', { v: n(e[0]!) })
                      : i === e.length
                        ? t('overview.from', { v: n(e[i - 1]!) })
                        : `${n(e[i - 1]!)} – ${n(e[i]!)}`}
                </li>
              );
            })}
          <li>
            <span className={css.dot} aria-hidden="true" />
            {t('scenario.facility')}
          </li>
          {zone && (
            <li>
              <span className={`${css.swatch} ${css.zone}`} aria-hidden="true" />
              {t(`scenario.zone.${zone}`)}
            </li>
          )}
        </ul>
      </section>

      <section className={page.section}>
        <h2>{t('scenario.byPlace')}</h2>
        {places.length === 0 ? (
          <p className={page.hint}>{t('scenario.nothing')}</p>
        ) : (
          <div className={page.scroll}>
            <table className={page.table}>
              <thead>
                <tr>
                  <th>{t('scenario.municipality')}</th>
                  {COLUMNS.map((c) => (
                    <th key={c} className={page.num}>
                      {t(`scenario.column.${c}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {places.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <Link to={`/entities/${p.id}`}>{p.name}</Link>
                    </td>
                    {COLUMNS.map((c) => (
                      <td key={c} className={page.num}>
                        {c === 'people_in_area' && most > 0 && (
                          <span className={css.bar} aria-hidden="true">
                            <span style={{ width: `${(100 * (p.values.get(c)?.value ?? 0)) / most}%` }} />
                          </span>
                        )}
                        <span className={c === 'people_in_area' ? css.beside : undefined}>
                          {told(p.values.get(c) ?? { value: 0 }, types.data?.indicators.get(c)?.unit ?? '', lang, t)}
                        </span>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={page.section}>
        <h2>{t('scenario.facilities')}</h2>
        {assets.length === 0 ? (
          <p className={page.hint}>{t('scenario.noFacilities')}</p>
        ) : (
          <div className={page.scroll}>
            <table className={page.table}>
              <thead>
                <tr>
                  <th>{t('scenario.facility')}</th>
                  <th>{t('scenario.type')}</th>
                  <th>{t('scenario.position')}</th>
                </tr>
              </thead>
              <tbody>
                {(whole ? assets : assets.slice(0, FIRST)).map((r) => (
                  <tr key={r.entity_id}>
                    <td>
                      <Link to={`/entities/${r.entity_id}`}>{r.entity}</Link>
                    </td>
                    <td>
                      <span
                        className={css.typeDot}
                        style={{ background: lookOf(String(r.attrs.type ?? '')).colour }}
                        aria-hidden="true"
                      />
                      {typeOf(r)}
                    </td>
                    <td>{r.attrs.inside === false ? t('scenario.near') : t('scenario.inside')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!whole && assets.length > FIRST && (
          <button type="button" className={`${page.button} ${page.more}`} onClick={() => setWhole(true)}>
            {t('scenario.moreFacilities', { n: formatNumber(assets.length, lang) })}
          </button>
        )}
      </section>

      <section className={page.section}>
        <h2>{t('scenario.files')}</h2>
        <p className={page.hint}>{t('scenario.filesHint')}</p>
        <p>
          <a href={`${file}csv`} download>
            {t('scenario.csv')}
          </a>
          {', '}
          <a href={`${file}geojson`} download>
            {t('scenario.geojson')}
          </a>
        </p>
        <Attribution credits={results.attribution} />
      </section>
    </>
  );
}

export function ScenarioResult({ run }: { run: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const results = useScenarioResults(run, lang);
  return (
    <Answer query={results}>
      {(data) =>
        data.run.summary ? (
          <>
            <section className={page.section} aria-label={t('scenario.result')}>
              <h2>{t('scenario.result')}</h2>
              <p className={page.hint}>
                {t('scenario.computed', {
                  time: formatTime(data.run.finished_at ?? data.run.base_time, lang),
                  base: formatTime(data.run.summary.base_time, lang),
                })}
              </p>
              <div className={page.card} style={{ marginTop: 14 }}>
                <Totals summary={data.run.summary} />
                <Limits summary={data.run.summary} />
              </div>
            </section>
            {isExposure(data.run.summary.assumptions) && <Details results={data} />}
          </>
        ) : null
      }
    </Answer>
  );
}
