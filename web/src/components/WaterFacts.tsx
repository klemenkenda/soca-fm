// What the state water cadastre says of a lake or a reservoir: which kind of water it is and how large.
import { useTranslation } from 'react-i18next';

import { formatArea, plainCode } from '../format';

const WATERS = ['water_body', 'reservoir'];

export function WaterFacts({ type, attrs }: { type: string; attrs: Record<string, unknown> }) {
  const { t, i18n } = useTranslation();
  const register = (attrs.register ?? {}) as Record<string, unknown>;
  if (!WATERS.includes(type) || register.source !== 'drsv_hidro') return null;
  // "lake or pond" is what the type itself is called
  const kind = register.dry === true ? 'dry' : register.kind === 'lake' ? null : register.kind;
  return (
    <>
      {typeof kind === 'string' && (
        <>
          <dt>{t('entity.waterKind')}</dt>
          <dd>{t(`entityMap.kind.${kind}`, { defaultValue: plainCode(kind) })}</dd>
        </>
      )}
      {typeof register.area_m2 === 'number' && register.area_m2 > 0 && (
        <>
          <dt>{t('entityMap.fact.area')}</dt>
          <dd>{t('entity.areaBy', { area: formatArea(register.area_m2, i18n.language) })}</dd>
        </>
      )}
    </>
  );
}
