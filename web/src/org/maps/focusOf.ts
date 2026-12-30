// The municipality of the portal as the area that a map opens on.
import { useMemo } from 'react';

import type { Focus } from '../../components/map/focus';
import { useOrg } from '../context';

export function useFocus(): Focus {
  const org = useOrg();
  return useMemo(
    () => ({
      key: org.slug,
      name: org.name,
      own: org.municipality.entity_id,
      around: org.neighbours.map((n) => n.entity_id),
      border: org.municipality.geometry,
      neighbours: org.neighbours.map((n) => n.geometry),
      box: org.box,
    }),
    [org],
  );
}
