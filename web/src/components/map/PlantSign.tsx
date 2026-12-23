// The symbol of a kind of power plant beside a word, and the word for what an object is, with it.
import { useTranslation } from 'react-i18next';

import own from './entityMap.module.css';
import type { Glyph } from './glyphs';
import { isPlantKind, PLANT_GLYPHS, plantColour, typeWord } from './plants';

/** A symbol in a box of 16 by 16, as on the map. */
export function GlyphPath({ glyph, colour }: { glyph: Glyph; colour: string }) {
  return (
    <path
      d={glyph.d}
      fill={colour}
      fillRule={glyph.odd ? 'evenodd' : 'nonzero'}
      transform={`translate(8 8) scale(${7.2 / glyph.half}) translate(${-glyph.x} ${-glyph.y})`}
    />
  );
}

export function PlantSign({ kind, size = 18 }: { kind: string | null | undefined; size?: number }) {
  if (!isPlantKind(kind)) return null;
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" className={own.sign} data-plant={kind}>
      <GlyphPath glyph={PLANT_GLYPHS[kind]} colour={plantColour(kind)} />
    </svg>
  );
}

/** What an object is: its type, of a power plant its kind with the symbol. */
export function TypeWord({ type, kind, nameOf }: { type: string; kind?: string | null; nameOf?: (type: string) => string }) {
  const { t } = useTranslation();
  const word = typeWord(t, type, kind, nameOf);
  if (!isPlantKind(kind)) return word;
  return (
    <span className={own.typeWord}>
      <PlantSign kind={kind} size={15} />
      {word}
    </span>
  );
}
