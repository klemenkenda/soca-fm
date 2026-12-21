// One total of a scenario with its unit.
import { useTranslation } from 'react-i18next';

import type { ScenarioTotal } from '../../api/scenarios';
import { told, unitOf } from './told';

export function Total({ total }: { total: ScenarioTotal }) {
  const { t, i18n } = useTranslation();
  const unit = unitOf(total.unit);
  return (
    <>
      {told(total, total.unit, i18n.language, t)}
      {unit && total.value != null && <small> {unit}</small>}
    </>
  );
}
