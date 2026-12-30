// How much of a municipality the map of a hazard has. Outside the map nothing is known, which must never look like safety.
import { useExposure } from '../api/queries';
import { coverOf } from '../components/exposure/choice';

export type Hazard = 'flood' | 'landslide' | 'wildfire';
/** A map that has nearly all buildings is taken as whole. */
export const WHOLE = 0.98;
/** Below this share numbers would say more of the map than of the place. */
export const HARDLY = 0.1;

/** The share of each municipality's buildings that the hazard's map has; the map of forests has no edge. `waitFor` is
 * what must have come before anything is said: without it a place that was not mapped would look safe. */
export function useCover(hazard: Hazard, enabled = true) {
  const edged = hazard !== 'wildfire';
  const valid = useExposure(edged ? hazard : 'landslide', 'valid', 'municipality', null, edged && enabled);
  return { cover: coverOf(edged ? (valid.data?.items ?? []) : undefined), waitFor: edged && enabled && !valid.isSuccess ? valid : null };
}
