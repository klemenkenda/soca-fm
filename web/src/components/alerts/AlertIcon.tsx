// The icon of an alert (see kinds.ts for what its parts mean). Drawn from constants as text, because
// Leaflet's markers take text too: the map and the lists show the same icon.
import css from './AlertIcon.module.css';
import type { Glyph, Shape } from './kinds';

const SHAPES: Record<Shape, { outline: string; glyph: string }> = {
  hazard: {
    outline:
      'M16 3.2c.7 0 1.3.3 1.7 1l12 20.9c.8 1.4-.2 3.1-1.8 3.1H4.1c-1.6 0-2.6-1.7-1.8-3.1l12-20.9c.4-.7 1-1 1.7-1Z',
    glyph: 'translate(9.2 12.4) scale(.567)',
  },
  sensor: { outline: 'M16 2.8a13.2 13.2 0 1 1 0 26.4 13.2 13.2 0 0 1 0-26.4Z', glyph: 'translate(7 7) scale(.75)' },
  source: {
    outline: 'M7 3.5h18A3.5 3.5 0 0 1 28.5 7v18a3.5 3.5 0 0 1-3.5 3.5H7A3.5 3.5 0 0 1 3.5 25V7A3.5 3.5 0 0 1 7 3.5Z',
    glyph: 'translate(7 7) scale(.75)',
  },
  report: {
    outline:
      'M14.2 2.6a2.6 2.6 0 0 1 3.6 0l11.6 11.6a2.6 2.6 0 0 1 0 3.6L17.8 29.4a2.6 2.6 0 0 1-3.6 0L2.6 17.8a2.6 2.6 0 0 1 0-3.6Z',
    glyph: 'translate(8.8 8.8) scale(.6)',
  },
};

/** On a grid of 24; `solid` parts are filled, `line` parts are drawn. */
const GLYPHS: Record<Glyph, { line?: string; solid?: string }> = {
  water: { line: 'M1.5 9c3.5-4 7 4 10.5 0s7 4 10.5 0M1.5 17c3.5-4 7 4 10.5 0s7 4 10.5 0' },
  air: { line: 'M7 19h10.5a4.3 4.3 0 0 0 .4-8.6A6.2 6.2 0 0 0 6 9.8 4.7 4.7 0 0 0 7 19Z' },
  radiation: {
    solid:
      'M7 3.34a10 10 0 0 1 10 0l-3 5.2a4 4 0 0 0-4 0ZM22 12a10 10 0 0 1-5 8.66l-3-5.2A4 4 0 0 0 16 12ZM7 20.66A10 10 0 0 1 2 12h6a4 4 0 0 0 2 3.46ZM12 10a2 2 0 1 1 0 4 2 2 0 0 1 0-4Z',
  },
  temperature: { line: 'M9 13.5V5a3 3 0 0 1 6 0v8.5a5 5 0 1 1-6 0ZM12 9v8' },
  wind: { line: 'M3 9h11a3 3 0 1 0-3-3M3 13h15a3 3 0 1 1-3 3M3 17h7a2 2 0 1 1-2 2' },
  other: { line: 'M12 3.5v11M12 20v.2' },
  silent: { line: 'M4 11.5a11.5 11.5 0 0 1 16 0M8 15.8a5.8 5.8 0 0 1 8 0M12 20v.1M4 3.5l16 17' },
  gap: { line: 'M1.5 16 5 8l3 5M16 13l3-6 3.5 9M11 18.5h.1M13.5 18.5h.1' },
  flatline: { line: 'M4 4v16h17M7.5 11.5H20' },
  range: { line: 'M3 10h18M3 20.5h18M12 16V3M8 6.5 12 2.5l4 4' },
  spike: { line: 'M1.5 18H8l4-14 4 14h6.5' },
  jump: { line: 'M2 6h9v12h11' },
  neighbour: {
    solid:
      'M5 15.5a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM11 17.5a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM9.5 11a2 2 0 1 1 0 4 2 2 0 0 1 0-4Z',
    line: 'M18.5 2.8a3 3 0 1 1 0 6 3 3 0 0 1 0-6Z',
  },
  jam: {
    // two cars, one behind the other
    line: 'M4 10.5v-3L6 3h12l2 4.5v3ZM4 21.5v-3L6 14h12l2 4.5v3Z',
  },
  system: { line: 'M3.5 4h17v6.5h-17ZM3.5 13.5h17V20h-17ZM7 7.2h.1M7 16.7h.1' },
};

/** The drawing as text: constants only, nothing from the data. */
export function alertSvg(shape: Shape, glyph: Glyph, size: number): string {
  const s = SHAPES[shape];
  const g = GLYPHS[glyph];
  return (
    `<svg width="${size}" height="${size}" viewBox="0 0 32 32" aria-hidden="true">` +
    `<path class="${css.halo}" d="${s.outline}"/><path class="${css.shape}" d="${s.outline}"/>` +
    `<g transform="${s.glyph}">` +
    (g.line ? `<path class="${css.line}" d="${g.line}"/>` : '') +
    (g.solid ? `<path class="${css.solid}" d="${g.solid}"/>` : '') +
    '</g></svg>'
  );
}

/** `expected`: from a forecast, drawn with a broken outline. */
export function levelClass(level: string, expected = false): string {
  return `${css.icon} ${expected ? `${css.expected} ` : ''}${level === 'alarm' ? css.alarm : level === 'warning' ? css.warning : css.info}`;
}

export function AlertIcon({
  shape,
  glyph,
  level,
  size = 26,
  expected = false,
}: {
  shape: Shape;
  glyph: Glyph;
  level: string;
  size?: number;
  expected?: boolean;
}) {
  return (
    <span
      className={levelClass(level, expected)}
      data-shape={shape}
      data-glyph={glyph}
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: alertSvg(shape, glyph, size) }}
    />
  );
}
