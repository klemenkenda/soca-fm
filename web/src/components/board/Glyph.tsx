import css from './board.module.css';
import { GLYPHS, type Kind, type Risk } from './marks';

/** The round icon of an event (filled) or a standing risk (outlined, in its own colour). */
export function Glyph({ of }: { of: Kind | Risk }) {
  return (
    <span className={css.disc} data-of={of}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d={GLYPHS[of]} />
      </svg>
    </span>
  );
}
