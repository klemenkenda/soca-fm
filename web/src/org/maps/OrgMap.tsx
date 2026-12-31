// The map of the places with measurements, opened on the municipality.
import '../words';

import { MapPage } from '../../pages/MapPage';
import { useFileNotes } from '../files';
import { useFocus } from './focusOf';
import css from './maps.module.css';

export function OrgMap() {
  const focus = useFocus();
  const files = useFileNotes();
  return (
    <div className={css.under}>
      <MapPage key={focus.key} focus={focus} fromFiles={files} />
    </div>
  );
}
