// The map of the places with measurements, opened on the municipality.
import '../words';

import { MapPage } from '../../pages/MapPage';
import { useFocus } from './focusOf';
import css from './maps.module.css';

export function OrgMap() {
  const focus = useFocus();
  return (
    <div className={css.under}>
      <MapPage key={focus.key} focus={focus} />
    </div>
  );
}
