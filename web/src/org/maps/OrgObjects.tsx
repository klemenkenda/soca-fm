// The map of what stands in the municipality.
import '../words';

import { EntityMapPage } from '../../pages/EntityMapPage';
import { useFocus } from './focusOf';

export function OrgObjects() {
  const focus = useFocus();
  return <EntityMapPage key={focus.key} focus={focus} />;
}
