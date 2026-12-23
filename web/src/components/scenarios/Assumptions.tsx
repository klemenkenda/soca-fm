// The assumptions of a scenario in words.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useEntity, useMapBase } from '../../api/queries';
import { isExposure, useRoadName, type ExposureSpec, type ScenarioSpec } from '../../api/scenarios';
import { formatNumber, plainCode } from '../../format';
import { placeName } from '../../placeName';
import page from '../../pages/page.module.css';

function Centre({ id }: { id: number }) {
  const { t, i18n } = useTranslation();
  const entity = useEntity(id, i18n.language);
  return <Link to={`/entities/${id}`}>{entity.data ? placeName(entity.data.name, t) : id}</Link>;
}

/** A section of a road by its name, with the number that tells it from others of that name. */
function Section({ section }: { section: string }) {
  const name = useRoadName(section).data;
  return <>{name ? `${name} (${section})` : section}</>;
}

/** Closed roads. A single line of the register has no name to ask for: its number. */
function ClosedRoads({ closed }: { closed: Exclude<ScenarioSpec, ExposureSpec>['closed'] }) {
  const { t } = useTranslation();
  return (
    <dl className={page.facts}>
      <dt>{t('scenario.closed')}</dt>
      <dd>
        {closed.map((c, i) => (
          <span key={i}>
            {i > 0 && ', '}
            {c.kind === 'entity' ? <Centre id={c.entity_id} /> : c.kind === 'section' ? <Section section={c.section} /> : c.ext_id}
          </span>
        ))}
      </dd>
    </dl>
  );
}

export function Assumptions({ spec }: { spec: ScenarioSpec }) {
  return isExposure(spec) ? <Exposure spec={spec} /> : <ClosedRoads closed={spec.closed} />;
}

function Exposure({ spec }: { spec: ExposureSpec }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const base = useMapBase();
  const f = spec.footprint;
  const names = new Map((base.data?.municipalities ?? []).map((m) => [m.entity_id, m.name]));
  return (
    <dl className={page.facts}>
      <dt>{t('scenario.footprint')}</dt>
      <dd>
        {f.kind === 'zone' && t(`scenario.zone.${f.scenario}`)}
        {f.kind === 'polygon' &&
          t('scenario.drawnWith', {
            n: formatNumber(
              f.polygon.coordinates.reduce((n, r) => n + r.length - 1, 0),
              lang,
            ),
          })}
        {f.kind === 'buffer' && (
          <>
            {t('scenario.within', { distance: formatNumber(f.metres, lang, 0) })} <Centre id={f.entity_id} />
          </>
        )}
      </dd>
      <dt>{t('scenario.area')}</dt>
      <dd>{spec.area?.length ? spec.area.map((id) => names.get(id) ?? id).join(', ') : t('scenario.wholeCountry')}</dd>
      {spec.asset_types?.length ? (
        <>
          <dt>{t('scenario.facilities')}</dt>
          <dd>{spec.asset_types.map((x) => t(`entityType.${x}`, { defaultValue: plainCode(x) })).join(', ')}</dd>
        </>
      ) : null}
    </dl>
  );
}
