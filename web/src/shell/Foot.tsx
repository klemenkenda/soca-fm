// A place at the lower edge of the window, under the page and as wide as it is. A page puts something there with `Foot`;
// at its end the page stops above it, so nothing is covered.
import { useSyncExternalStore, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

let place: HTMLElement | null = null;
const listeners = new Set<() => void>();
const set = (at: HTMLElement | null) => {
  place = at;
  listeners.forEach((changed) => changed());
};
const listen = (changed: () => void) => {
  listeners.add(changed);
  return () => listeners.delete(changed);
};

/** Where it is: once in every frame of a page. */
export const FootPlace = ({ className }: { className?: string }) => <div ref={set} className={className} />;

/** Nothing where the page stands in no frame. */
export function Foot({ children }: { children: ReactNode }) {
  const at = useSyncExternalStore(listen, () => place);
  return at && createPortal(children, at);
}
