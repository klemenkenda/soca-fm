import type { CSSProperties } from 'react';

import { eventColour, quakeColour } from '../../colours';
import css from './board.module.css';
import { GLYPHS, type Kind, type Risk } from './marks';

const RISKS = new Set<string>(['flood', 'landslide', 'wildfire']);

/** The round icon of an event (filled, in the colour of its kind; an earthquake in that of its magnitude) or of a
 * standing risk (outlined, in its own colour). */
export function Glyph({ of, magnitude }: { of: Kind | Risk; magnitude?: number | null }) {
  const colour = RISKS.has(of) ? undefined : of === 'quake' ? quakeColour(magnitude) : eventColour(of);
  return (
    <span className={css.disc} data-of={of} style={colour ? ({ '--kind': colour } as CSSProperties) : undefined}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d={GLYPHS[of]} />
      </svg>
    </span>
  );
}
