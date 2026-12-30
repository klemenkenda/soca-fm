// The map of what stands in the municipality.
import '../words';

import { EntityMapPage } from '../../pages/EntityMapPage';
import { useFocus } from './focusOf';
import css from './maps.module.css';

export function OrgObjects() {
  const focus = useFocus();
  return (
    <div className={css.under}>
      <EntityMapPage key={focus.key} focus={focus} />
    </div>
  );
}
