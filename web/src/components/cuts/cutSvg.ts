// The mark of a power cut: a plug, crossed out. As text, because Leaflet's markers take text; constants only.
import css from './cuts.module.css';
import type { CutState } from './cuts';

const PINS = 'M8.500 2.500v6M15.500 2.500v6M12 18v4';
const BODY = 'M5.500 9h13v2.500a6.500 6.500 0 0 1-13 0Z';
const SLASH = 'M3 3.500l18 17.500';

/** `near`: a broken ring, the place is known only by its settlement. */
export function cutSvg(near = false): string {
  return (
    '<svg viewBox="0 0 32 32" aria-hidden="true">' +
    `<circle class="${css.edge}" cx="16" cy="16" r="15"/><circle class="${css.body}" cx="16" cy="16" r="${near ? 11.5 : 13}"/>` +
    (near ? `<circle class="${css.near}" cx="16" cy="16" r="14"/>` : '') +
    `<g transform="translate(${near ? '7 7) scale(.75)' : '5.500 5.500) scale(.875)'}">` +
    `<path class="${css.line}" d="${PINS}"/><path class="${css.solid}" d="${BODY}"/>` +
    `<path class="${css.gap}" d="${SLASH}"/><path class="${css.line}" d="${SLASH}"/></g></svg>`
  );
}

export const cutClass = (state: CutState): string => `${css.cut} ${css[state]}`;
