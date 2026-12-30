// Places too many for a list, on the map of the municipality: a colour for how it is there, its words to the pointer, and
// a click opens the place.
import { lazy, Suspense } from 'react';

import { useMapBase } from '../../api/queries';
import { useGo } from '../../components/Link';
import type { Dot } from '../../components/map/Leaflet';
import { Loading } from '../../components/states';
import { useTheme } from '../../hooks';
import { useFocus } from '../maps/focusOf';
import css from './places.module.css';

const LeafletMap = lazy(() => import('../../components/map/Leaflet').then((m) => ({ default: m.LeafletMap })));

export function PlacesMap({ dots, label, legend }: { dots: Dot[]; label: string; legend: { colour: string; words: string }[] }) {
  const base = useMapBase();
  const focus = useFocus();
  const go = useGo();
  const [theme] = useTheme();
  return (
    <>
      <div className={css.map}>
        <Suspense fallback={<Loading />}>
          <LeafletMap inPage base={base.data} dots={dots} cells={[]} cellDeg={0.05} selected={null} basemap="muted" dark={theme === 'dark'} onPick={(id) => void go(`/entities/${id}`)} label={label} focus={focus} />
        </Suspense>
      </div>
      <ul className={css.legend}>
        {legend.map(({ colour, words }) => (
          <li key={words}>
            <i style={{ background: colour }} />
            {words}
          </li>
        ))}
      </ul>
    </>
  );
}
