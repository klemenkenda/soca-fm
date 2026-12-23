import type { CutState } from './cuts';
import { cutClass, cutSvg } from './cutSvg';

/** Full: without power now, black and yellow when nobody planned it. An outline: announced. */
export function CutIcon({ state, near }: { state: CutState; near?: boolean }) {
  return <span className={cutClass(state)} data-cut={state} aria-hidden="true" dangerouslySetInnerHTML={{ __html: cutSvg(near) }} />;
}
