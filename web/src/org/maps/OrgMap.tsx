// The map of the places with measurements, opened on the municipality.
import '../words';

import { MapPage } from '../../pages/MapPage';
import { useFocus } from './focusOf';

export function OrgMap() {
  const focus = useFocus();
  return <MapPage key={focus.key} focus={focus} />;
}
