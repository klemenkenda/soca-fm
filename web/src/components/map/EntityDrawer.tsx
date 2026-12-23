// What is known of an object chosen on the map of objects: its register's facts and its ties to
// other objects, each of which can be chosen in turn. Measurements are on the object's own page.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import type { Schemas } from '../../api/client';
import { useEntity } from '../../api/queries';
import { formatArea, formatNumber, plainCode } from '../../format';
import { Attribution } from '../Attribution';
import { Answer } from '../states';
import { WaterOnMap } from '../WaterToday';
import { placeName } from '../../placeName';
import own from './entityMap.module.css';
import { betweenOf } from './grid';
import css from './map.module.css';
import { PlantProduction } from './PlantProduction';
import { TypeWord } from './PlantSign';

type Detail = Schemas['EntityDetail'];
type Tie = Schemas['RelationTo'];
const TIES_SHOWN = 12;

function Facts({ data }: { data: Detail }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const attrs: Record<string, unknown> = data.attrs ?? {};
  const register = (attrs.register ?? {}) as Record<string, unknown>;
  const facts: [string, string][] = [];
  const add = (key: string, value: unknown, unit = '', digits = 1) => {
    if (typeof value === 'number' && value > 0) facts.push([key, `${formatNumber(value, lang, digits)}${unit}`]);
    else if (typeof value === 'string' && value) facts.push([key, value]);
    else if (Array.isArray(value) && value.length > 0) facts.push([key, `${value.join(', ')}${unit}`]);
  };
  if (typeof register.kind === 'string' && register.kind !== 'lake' && !data.plant_kind) // which is what it is called above
    add('kind', t(`entityMap.kind.${register.kind}`, { defaultValue: plainCode(register.kind) }));
  if (register.dry === true) add('kind', t('entityMap.kind.dry'));
  add('address', register.address);
  add('operator', register.operators ?? attrs.operator ?? attrs.franchise);
  if (data.power_mw != null) {
    const power = t('entityMap.megawatts', { n: formatNumber(data.power_mw, lang, 3) });
    const whose = data.power_source === register.publisher ? null : data.power_source; // named below
    add('power', whose ? `${power} (${whose})` : power);
  }
  add('voltage', register.voltage_kv, ' kV', 0);
  if (register.likely === true) add('certainty', t('entityMap.likely'));
  add('length', register.length_km ?? attrs.length_km, ' km');
  add('area', register.area_km2, ' km²');
  if (typeof register.area_m2 === 'number' && register.area_m2 > 0) add('area', formatArea(register.area_m2, lang));
  add('section', register.section);
  add('publisher', register.publisher);
  if (data.lat != null && data.geom_quality !== 'exact') add('position', t(`geomQuality.${data.geom_quality}`));
  return (
    <dl className={own.facts}>
      {facts.map(([key, value]) => (
        <div key={key}>
          <dt>{t(`entityMap.fact.${key}`)}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

interface Choice {
  nameOf: (type: string) => string;
  onPick: (id: number) => void;
}

function Ties({ ties, nameOf, onPick }: Choice & { ties: Tie[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const by = new Map<string, Tie[]>();
  for (const r of ties) by.set(`${r.type}.${r.direction}`, [...(by.get(`${r.type}.${r.direction}`) ?? []), r]);
  if (by.size === 0) return <p className={css.hint}>{t('entityMap.noTies')}</p>;
  return [...by].map(([key, list]) => (
    <section key={key} className={own.ties}>
      <h3>{t(`relation.${key}`, { defaultValue: plainCode(key.split('.')[0]!) })}</h3>
      <ul className={css.unplaced}>
        {list.slice(0, TIES_SHOWN).map((r) => (
          <li key={r.entity_id}>
            <button type="button" onClick={() => onPick(r.entity_id)}>
              <span className={css.srcName}>{placeName(r.name, t)}</span>
              <span className={css.n}>
                <TypeWord type={r.entity_type} kind={r.plant_kind} nameOf={nameOf} />
              </span>
            </button>
          </li>
        ))}
      </ul>
      {list.length > TIES_SHOWN && (
        <p className={css.hint}>{t('entityMap.more', { n: formatNumber(list.length - TIES_SHOWN, lang) })}</p>
      )}
    </section>
  ));
}

export function EntityDrawer({ id, onClose, nameOf, onPick }: Choice & { id: number; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const entity = useEntity(id, i18n.language);
  return (
    <aside className={css.drawer} aria-label={t('entityMap.object')}>
      <button type="button" className={css.close} onClick={onClose} aria-label={t('map.close')}>
        ×
      </button>
      <Answer query={entity}>
        {(data) => (
          <>
            <h2 className={css.drawerTitle}>{placeName(data.name, t)}</h2>
            <p className={css.drawerSub}>
              <TypeWord type={data.type} kind={data.plant_kind} nameOf={nameOf} />. <Link to={`/entities/${data.entity_id}`}>{t('entityMap.open')}</Link>
            </p>
            {betweenOf(data).length === 2 && <p className={css.hint}>{t('grid.runs', { a: betweenOf(data)[0], b: betweenOf(data)[1] })}</p>}
            {data.lat == null && <p className={css.hint}>{t('entityMap.noPlace')}</p>}
            <Facts data={data} />
            <PlantProduction data={data} />
            <WaterOnMap data={data} />
            <Ties ties={data.relations ?? []} nameOf={nameOf} onPick={onPick} />
            <Attribution credits={data.attribution} />
          </>
        )}
      </Answer>
    </aside>
  );
}
