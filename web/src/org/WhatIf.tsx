// "What if": what stands in the zones of landslides and wildfire in the municipality, and beside it. The sums are counted
// beforehand; nothing is computed here. Floods stand with the rivers where the portal has that dashboard.
import './words';

import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useExposure, type ExposureItem } from '../api/queries';
import { Attribution } from '../components/Attribution';
import { coverOf } from '../components/exposure/choice';
import { Link } from '../components/Link';
import { Answer } from '../components/states';
import status from '../components/status/status.module.css';
import { formatCount, formatNumber } from '../format';
import { placeName } from '../placeName';
import { useOrg } from './context';
import org from './org.module.css';
import css from './whatIf.module.css';

const DEGREES = { landslide: ['medium', 'high', 'very_high'], wildfire: ['low', 'medium', 'high', 'very_high'], flood: ['Q10', 'Q100', 'Q500'] } as const;
type Hazard = keyof typeof DEGREES;
type Degree = (typeof DEGREES)[Hazard][number];
const FIRST: Record<Hazard, Degree> = { landslide: 'high', wildfire: 'high', flood: 'Q100' };
/** For people who are no admins the water supply is left out, as on the other pages of a portal. */
const WATER_SUPPLY = new Set(['water_source', 'water_treatment', 'reservoir', 'supply_area']);
/** A map that has nearly all buildings is taken as whole. */
const WHOLE = 0.98;

export function OrgWhatIf() {
  const { t } = useTranslation();
  const { boards } = useOrg();
  const floods = boards.includes('floods');
  const hazards: Hazard[] = floods ? ['landslide', 'wildfire'] : ['landslide', 'wildfire', 'flood'];
  const [hazard, setHazard] = useState<Hazard>('landslide');
  const [degree, setDegree] = useState<Degree>(FIRST.landslide);
  return (
    <>
      <p className={org.lead}>{t('orgWhatIf.lead')}</p>
      <div className={status.choice} role="group" aria-label={t('exposure.hazard')}>
        {hazards.map((h) => (
          <button key={h} type="button" aria-pressed={h === hazard} onClick={() => { setHazard(h); setDegree(FIRST[h]); }}>
            {t(`exposure.hazards.${h}`)}
          </button>
        ))}
      </div>
      <div className={status.choice} role="group" aria-label={t('exposure.degree')}>
        {DEGREES[hazard].map((d) => (
          <button key={d} type="button" aria-pressed={d === degree} onClick={() => setDegree(d)}>
            {t(`exposure.degrees.${hazard}.${d}`)}
          </button>
        ))}
      </div>
      <p className={css.about}>{t(`orgWhatIf.${hazard}`)}</p>
      <div className={css.page}>
        <Here hazard={hazard} degree={degree} />
        <Beside hazard={hazard} degree={degree} />
        {floods && (
          <section className={org.card} aria-label={t('orgWhatIf.floods')}>
            <h2>{t('orgWhatIf.floods')}</h2>
            <p>{t('orgWhatIf.floodsText')}</p>
            <Link to="/dashboards/floods">{t('orgWhatIf.floodsLink')}</Link>
          </section>
        )}
        <section className={org.card} aria-label={t('orgWhatIf.not')}>
          <h2>{t('orgWhatIf.not')}</h2>
          <p>{t('orgWhatIf.outage')}</p>
        </section>
      </div>
    </>
  ); // prettier-ignore
}

/** The share of each municipality's buildings that the hazard's map has; the map of forests has no edge. `waitFor` is
 * what must have come before anything is said: without it a place that was not mapped would look safe. */
function useCover(hazard: Hazard) {
  const edged = hazard !== 'wildfire';
  const valid = useExposure(edged ? hazard : 'landslide', 'valid', 'municipality', null, edged);
  return { cover: coverOf(edged ? (valid.data?.items ?? []) : undefined), waitFor: edged && !valid.isSuccess ? valid : null };
}

function Here({ hazard, degree }: { hazard: Hazard; degree: Degree }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { municipality } = useOrg();
  const query = useExposure(hazard, degree, 'category', municipality.entity_id);
  const { cover: coverAt, waitFor } = useCover(hazard);
  const cover = coverAt(municipality.entity_id);
  return (
    <section className={org.card} aria-label={municipality.name}>
      <h2>{municipality.name}</h2>
      <Answer query={waitFor ?? query}>
        {(d) => {
          if (cover === 0) return <p className={org.quiet}>{t('exposure.unmappedLong')}</p>;
          const buildings = d.items.filter((x) => x.subject === 'building');
          const things = d.items.filter((x) => x.subject === 'entity' && x.n > 0 && !WATER_SUPPLY.has(x.category ?? ''));
          const sum = (of: 'n' | 'n_all' | 'people') => buildings.reduce((a, x) => a + (x[of] ?? 0), 0);
          const people = sum('people');
          return (
            <>
              {cover < WHOLE && <p>{t('orgWhatIf.part', { share: formatNumber(100 * cover, lang, 0) })}</p>}
              <dl className={css.counts}>
                <dt>{t('orgWhatIf.buildings')}</dt>
                <dd><b>{formatCount(sum('n'), lang)}</b> <small>{t('orgWhatIf.ofAll', { n: formatCount(sum('n_all'), lang) })}</small></dd>
                <dt>{t('orgWhatIf.people')}</dt>
                <dd><b>{people > 0 && people < 10 ? t('orgWhatIf.fewer') : formatNumber(Math.round(people / 10) * 10, lang, 0)}</b> <small>{t('orgWhatIf.estimate')}</small></dd>
              </dl>
              {sum('n') === 0 && things.length === 0 && <p className={org.quiet}>{t('orgWhatIf.nothing')}</p>}
              <div className={css.lists}>
                <List title={t('orgWhatIf.uses')} rows={buildings.filter((x) => x.n > 0)} names="exposure.use" />
                <List title={t('orgWhatIf.things')} rows={things} names="exposure.facility" />
              </div>
              <Attribution credits={d.attribution} />
            </>
          );
        }}
      </Answer>
    </section>
  ); // prettier-ignore
}

function List({ title, rows, names }: { title: string; rows: ExposureItem[]; names: string }) {
  const { t, i18n } = useTranslation();
  if (rows.length === 0) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul className={org.places}>
        {rows.map((x) => (
          <li key={x.category}>
            <span>{t(`${names}.${x.category}`)}</span>
            <span><b>{formatCount(x.n, i18n.language)}</b> <small>{t('orgWhatIf.ofAll', { n: formatCount(x.n_all, i18n.language) })}</small></span>
          </li>
        ))}
      </ul>
    </div>
  ); // prettier-ignore
}

/** The share of the buildings in each municipality. One that the map does not have gets no bar: that is no zero. */
function Beside({ hazard, degree }: { hazard: Hazard; degree: Degree }) {
  const { t, i18n } = useTranslation();
  const { municipality, neighbours } = useOrg();
  const query = useExposure(hazard, degree, 'municipality');
  const { cover, waitFor } = useCover(hazard);
  if (neighbours.length === 0) return null;
  return (
    <section className={org.card} aria-label={t('orgWhatIf.beside')}>
      <h2>{t('orgWhatIf.beside')}</h2>
      <p className={css.about}>{t('orgWhatIf.besideLead')}</p>
      <Answer query={waitFor ?? query}>
        {(d) => {
          const rows = [municipality, ...neighbours].map((town) => {
            const found = d.items.find((x) => x.municipality_id === town.entity_id);
            return { town, covered: cover(town.entity_id), share: found && found.n_all > 0 ? found.n / found.n_all : null };
          });
          const top = Math.max(0.001, ...rows.map((r) => r.share ?? 0));
          return (
            <ul className={css.rows}>
              {rows.map(({ town, covered, share }) => (
                <li key={town.entity_id} data-own={town === municipality || undefined}>
                  <span>
                    {placeName(town.name, t)}
                    {covered > 0 && covered < WHOLE && <small> {t('orgWhatIf.partly')}</small>}
                  </span>
                  <span className={css.track} aria-hidden="true">
                    {covered > 0 && share !== null && <b style={{ width: `${(100 * share) / top}%` }} />}
                  </span>
                  {covered > 0 && share !== null ? <b>{formatNumber(100 * share, i18n.language, 1)} %</b> : <small>{t('orgWhatIf.unmapped')}</small>}
                </li>
              ))}
            </ul>
          );
        }}
      </Answer>
    </section>
  );
}
