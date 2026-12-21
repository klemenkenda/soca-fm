// The widgets of a dashboard on hazards: a map of municipalities, the numbers, a ranking and, for admins, the single
// buildings. They all follow one choice, made in the bar at the top or by a click on the map.
import { lazy, Suspense, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  useExposedBuildings,
  useExposure,
  useMapBase,
  useMe,
  type ExposedBuilding,
  type ExposureItem,
} from '../api/queries';
import { hasRole } from '../auth';
import { Attribution } from '../components/Attribution';
import {
  coverOf,
  DEGREES,
  HAZARDS,
  MAPPED_IN_PART,
  MEASURES,
  roundPeople,
  sayValue,
  useExposureChoice,
  valueOf,
  type Hazard,
} from '../components/exposure/choice';
import css from '../components/exposure/exposure.module.css';
import type { Area } from '../components/exposure/RiskMap';
import { sequential } from '../components/overview/geo';
import { Answer, Loading, NoData } from '../components/states';
import { formatNumber, formatTime, plainCode } from '../format';
import dash from './dashboard.module.css';

const RiskMap = lazy(() => import('../components/exposure/RiskMap'));

/** Buildings listed before the reader asks for all: a long list would push the rest of the page away. */
const FIRST = 14;
/** Below this part of its buildings on the hazard's map a municipality is marked as mapped in part. */
const WHOLE = 0.95;
/** The colour of a building by its place among the degrees, the worst first. */
const WORST = ['var(--heat-6)', 'var(--heat-4)', 'var(--heat-3)', 'var(--heat-2)'];
const placeOf = (hazard: Hazard, degree: string) => (DEGREES[hazard] as readonly string[]).indexOf(degree);

/** The choices above an exposure dashboard. */
export function ExposureBar({ first }: { first: Hazard }) {
  const { t } = useTranslation();
  const { hazard, degree, measure, set } = useExposureChoice(first);
  return (
    <>
      <div className={dash.segment} role="group" aria-label={t('exposure.hazard')}>
        {HAZARDS.map((h) => (
          <button
            key={h}
            type="button"
            aria-pressed={h === hazard}
            onClick={() => set({ hazard: h, degree: null, building: null })}
          >
            {t(`exposure.hazards.${h}`)}
          </button>
        ))}
      </div>
      <label className={dash.choice}>
        <span>{t('exposure.degree')}</span>
        <select value={degree} onChange={(e) => set({ degree: e.target.value, building: null })}>
          {DEGREES[hazard].map((d) => (
            <option key={d} value={d}>
              {t(`exposure.degrees.${hazard}.${d}`)}
            </option>
          ))}
        </select>
      </label>
      <label className={dash.choice}>
        <span>{t('exposure.measure')}</span>
        <select value={measure} onChange={(e) => set({ measure: e.target.value })}>
          {MEASURES.map((m) => (
            <option key={m} value={m}>
              {t(`exposure.measures.${m}`)}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}

function useMunicipalities(first: Hazard) {
  const choice = useExposureChoice(first);
  const inside = useExposure(choice.hazard, choice.degree, 'municipality');
  const part = MAPPED_IN_PART[choice.hazard];
  const valid = useExposure(choice.hazard, 'valid', 'municipality', null, part);
  const cover = useMemo(() => coverOf(part ? (valid.data?.items ?? []) : undefined), [part, valid.data]);
  // without the map's reach a zero would look safe, so the numbers wait for it
  const query = part && !valid.isSuccess ? valid : inside;
  return { choice, inside, query, cover };
}

/** The single buildings, for an admin who chose a municipality. */
function useBuildings(first: Hazard) {
  const choice = useExposureChoice(first);
  const me = useMe();
  const admin = hasRole(me.data, 'admin');
  const query = useExposedBuildings(choice.hazard, choice.degree, choice.municipality, admin);
  return { choice, admin, query };
}

const colourOf = (b: ExposedBuilding, hazard: Hazard) => WORST[placeOf(hazard, b.worst)] ?? WORST[0]!;

export function ExposureMap({ first }: { first: Hazard }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const base = useMapBase();
  const { choice, inside, query, cover } = useMunicipalities(first);
  const { hazard, degree, measure, municipality, building, set } = choice;
  const houses = useBuildings(first);
  const rows = useMemo(() => inside.data?.items ?? [], [inside.data]);

  const classes = useMemo(
    () =>
      sequential(
        rows
          .filter((r) => cover(r.municipality_id) > 0)
          .map((r) => valueOf(r, measure) ?? 0)
          .filter((v) => v > 0),
      ),
    [rows, measure, cover],
  );
  const areas = useMemo(() => {
    const out = new Map<number, Area>();
    for (const r of rows) {
      if (r.municipality_id == null) continue;
      const part = cover(r.municipality_id);
      const value = valueOf(r, measure);
      const both = (kind: 'people' | 'buildings', n: string) =>
        `${t(`exposure.measures.${kind}`)}: ${n} (${sayValue(valueOf(r, `${kind}_share`), `${kind}_share`, lang)})`;
      out.set(r.municipality_id, {
        colour: value ? classes.colours[classes.classOf(value)]! : 'var(--chip)',
        unmapped: part === 0,
        partly: part > 0 && part < WHOLE,
        tip:
          part === 0
            ? [r.municipality ?? '', t('exposure.unmapped')]
            : [
                r.municipality ?? '',
                both('people', sayValue(r.people ?? 0, 'people', lang)),
                both('buildings', formatNumber(r.n, lang)),
                ...(part < WHOLE ? [t('exposure.partly', { share: formatNumber(100 * part, lang, 0) })] : []),
              ],
      });
    }
    return out;
  }, [rows, measure, cover, classes, t, lang]);
  const points = useMemo(
    () =>
      (houses.query.data?.items ?? []).map((b) => ({
        ...b,
        colour: colourOf(b, hazard),
        tip: [
          t(`exposure.use.${b.use}`, { defaultValue: plainCode(b.use) }),
          t(`exposure.degrees.${hazard}.${b.worst}`),
          b.area_m2 != null ? `${formatNumber(b.area_m2, lang, 0)} m²` : '',
        ].filter(Boolean),
      })),
    [houses.query.data, hazard, t, lang],
  );
  const say = (v: number) => sayValue(v, measure, lang);
  const e = classes.edges;

  return (
    <Answer query={query}>
      {() => (
        <div className={css.mapWrap}>
          <Suspense fallback={<Loading />}>
            <RiskMap
              base={base.data}
              areas={areas}
              selected={municipality}
              onPick={(id) => set({ municipality: id, building: null })}
              buildings={points}
              building={building}
              onBuilding={(id) => set({ building: id })}
              label={t('exposure.mapLabel', { hazard: t(`exposure.hazards.${hazard}`) })}
            />
          </Suspense>
          {municipality && houses.admin ? (
            <ol className={css.legend} aria-label={t('overview.legend')}>
              {DEGREES[hazard].slice(0, placeOf(hazard, degree) + 1).map((d, i) => (
                <li key={d}>
                  <span className={css.dot} style={{ background: WORST[i] }} aria-hidden="true" />
                  {t(`exposure.degrees.${hazard}.${d}`)}
                </li>
              ))}
              {houses.query.isPending && <li>{t('state.loading')}</li>}
              {houses.query.isError && <li>{t('state.failed')}</li>}
            </ol>
          ) : (
            <ol className={css.legend} aria-label={t('overview.legend')}>
              <li>{t(`exposure.measures.${measure}`)}</li>
              <li>
                <span className={css.swatch} style={{ background: 'var(--chip)' }} aria-hidden="true" />
                {say(0)}
              </li>
              {classes.colours.map((colour, i) => (
                <li key={colour}>
                  <span className={css.swatch} style={{ background: colour }} aria-hidden="true" />
                  {e.length === 0
                    ? t('overview.all')
                    : i === 0
                      ? t('overview.below', { v: say(e[0]!) })
                      : i === e.length
                        ? t('overview.from', { v: say(e[i - 1]!) })
                        : `${say(e[i - 1]!)} – ${say(e[i]!)}`}
                </li>
              ))}
              {MAPPED_IN_PART[hazard] && (
                <>
                  <li>
                    <span className={css.swatch} data-kind="partly" aria-hidden="true" />
                    {t('exposure.partlyKey')}
                  </li>
                  <li>
                    <span className={css.swatch} data-kind="unmapped" aria-hidden="true" />
                    {t('exposure.unmapped')}
                  </li>
                </>
              )}
            </ol>
          )}
          <Attribution credits={inside.data?.attribution} />
        </div>
      )}
    </Answer>
  );
}

const sum = (rows: ExposureItem[], of: (r: ExposureItem) => number | null | undefined) =>
  rows.reduce((total, r) => total + (of(r) ?? 0), 0);

export function ExposureSummary({ first }: { first: Hazard }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { choice, inside, query, cover } = useMunicipalities(first);
  const { hazard, degree, municipality } = choice;
  const kinds = useExposure(hazard, degree, 'category', municipality);
  const name = municipality && inside.data?.items.find((r) => r.municipality_id === municipality)?.municipality;
  const part = municipality ? cover(municipality) : 1;
  return (
    <Answer query={query}>
      {() => (
        <Answer query={kinds}>
          {(d) => {
            const buildings = d.items.filter((r) => r.subject === 'building');
            const critical = d.items.filter((r) => r.subject === 'entity' && r.n > 0);
            const of = (n: number) => t('exposure.of', { total: formatNumber(n, lang, 0) });
            return (
              <>
                <p className={css.where}>{name || t('exposure.country')}</p>
                {part === 0 && <p className={css.warn}>{t('exposure.unmappedLong')}</p>}
                {part > 0 && part < WHOLE && (
                  <p className={css.warn}>{t('exposure.partly', { share: formatNumber(100 * part, lang, 0) })}</p>
                )}
                {part > 0 && (
                  <>
                    <dl className={css.numbers}>
                      <div>
                        <dt>{t('exposure.measures.people')}</dt>
                        <dd>{sayValue(sum(buildings, (r) => r.people), 'people', lang)}</dd>
                        <small>{of(roundPeople(sum(buildings, (r) => r.people_all)))}</small>
                      </div>
                      <div>
                        <dt>{t('exposure.measures.buildings')}</dt>
                        <dd>{formatNumber(sum(buildings, (r) => r.n), lang)}</dd>
                        <small>{of(sum(buildings, (r) => r.n_all))}</small>
                      </div>
                    </dl>
                    <Kinds title={t('exposure.byUse')} rows={buildings.filter((r) => r.n > 0)} group="use" />
                    <Kinds title={t('exposure.critical')} rows={critical} group="facility" />
                  </>
                )}
                {d.refreshed_at && (
                  <p className={dash.note}>{t('exposure.counted', { time: formatTime(d.refreshed_at, lang) })}</p>
                )}
                <Attribution credits={d.attribution} />
              </>
            );
          }}
        </Answer>
      )}
    </Answer>
  );
}

function Kinds({ title, rows, group }: { title: string; rows: ExposureItem[]; group: 'use' | 'facility' }) {
  const { t, i18n } = useTranslation();
  if (rows.length === 0) return null;
  return (
    <>
      <h3 className={css.sub}>{title}</h3>
      <table className={css.table}>
        <tbody>
          {rows.map((r) => (
            <tr key={r.category}>
              <td>{t(`exposure.${group}.${r.category}`, { defaultValue: plainCode(r.category ?? '') })}</td>
              <td className={css.num}>{formatNumber(r.n, i18n.language)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

export function ExposureRanking({ first, top }: { first: Hazard; top: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { choice, inside, query, cover } = useMunicipalities(first);
  const { measure, municipality, set } = choice;
  const rows = (inside.data?.items ?? [])
    .filter((r) => cover(r.municipality_id) > 0 && (valueOf(r, measure) ?? 0) > 0)
    .sort((a, b) => valueOf(b, measure)! - valueOf(a, measure)!)
    .slice(0, top);
  return (
    <Answer query={query} isEmpty={() => rows.length === 0}>
      {() => (
        <table className={css.table}>
          <thead>
            <tr>
              <th>{t('exposure.municipality')}</th>
              <th className={css.num}>{t(`exposure.measures.${measure}`)}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.municipality_id} data-chosen={r.municipality_id === municipality || undefined}>
                <td>
                  <button
                    type="button"
                    className={css.link}
                    onClick={() => set({ municipality: r.municipality_id!, building: null })}
                  >
                    {r.municipality}
                  </button>
                </td>
                <td className={css.num}>{sayValue(valueOf(r, measure), measure, lang)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Answer>
  );
}

export function ExposureBuildings({ first, top }: { first: Hazard; top: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { choice, admin, query } = useBuildings(first);
  const { hazard, municipality, building, set } = choice;
  const [use, setUse] = useState('');
  const [whole, setWhole] = useState(false);
  const say = (code: string) => t(`exposure.use.${code}`, { defaultValue: plainCode(code) });
  if (!admin) return <p className={dash.quiet}>{t('exposure.adminsOnly')}</p>;
  if (!municipality) return <p className={dash.quiet}>{t('exposure.chooseMunicipality')}</p>;
  return (
    <Answer query={query} isEmpty={(d) => d.items.length === 0}>
      {(d) => {
        const uses = [...new Set(d.items.map((b) => b.use))].sort((a, b) => say(a).localeCompare(say(b), lang));
        const chosen = uses.includes(use) ? use : '';
        const found = d.items.filter((b) => !chosen || b.use === chosen);
        const n = (v: number | null | undefined) => (v == null ? '–' : formatNumber(v, lang, 0));
        return (
          <>
            <div className={css.bar}>
              <label>
                {t('exposure.useOf')}{' '}
                <select value={chosen} onChange={(e) => setUse(e.target.value)}>
                  <option value="">{t('exposure.allUses')}</option>
                  {uses.map((u) => (
                    <option key={u} value={u}>
                      {say(u)}
                    </option>
                  ))}
                </select>
              </label>
              <span>{t('exposure.shown', { n: n(Math.min(top, found.length)), total: n(found.length) })}</span>
            </div>
            {found.length === 0 ? (
              <NoData />
            ) : (
              <table className={css.table}>
                <thead>
                  <tr>
                    <th>{t('exposure.useOf')}</th>
                    <th>{t('exposure.degree')}</th>
                    <th className={css.num}>{t('exposure.area')}</th>
                    <th className={css.num}>{t('exposure.floors')}</th>
                    <th className={css.num}>{t('exposure.dwellings')}</th>
                    <th className={css.num}>{t('exposure.built')}</th>
                  </tr>
                </thead>
                <tbody>
                  {found.slice(0, whole ? top : Math.min(top, FIRST)).map((b) => (
                    <tr key={b.building_id} data-chosen={b.building_id === building || undefined}>
                      <td>
                        <button
                          type="button"
                          className={css.link}
                          title={t('exposure.cadastre', { id: b.building_id })}
                          onClick={() => set({ building: b.building_id })}
                        >
                          {say(b.use)}
                        </button>
                      </td>
                      <td>{t(`exposure.degrees.${hazard}.${b.worst}`)}</td>
                      <td className={css.num}>{n(b.area_m2)}</td>
                      <td className={css.num}>{n(b.floors)}</td>
                      <td className={css.num}>{n(b.dwellings)}</td>
                      <td className={css.num}>{b.built ?? '–'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {!whole && Math.min(top, found.length) > FIRST && (
              <button type="button" className={css.link} onClick={() => setWhole(true)}>
                {t('exposure.showAll', { n: n(Math.min(top, found.length)) })}
              </button>
            )}
            <Attribution credits={d.attribution} />
          </>
        );
      }}
    </Answer>
  );
}
