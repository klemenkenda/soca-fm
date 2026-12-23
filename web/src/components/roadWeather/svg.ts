// The mark as text, because Leaflet's markers take text; constants only.
import { ROAD_GLYPHS, type RoadMark } from './glyphs';
import css from './roadWeather.module.css';

export const roadSvg = (kind: RoadMark): string =>
  `<svg viewBox="0 0 32 32" aria-hidden="true"><circle class="${css.disc}" cx="16" cy="16" r="15"/>` +
  `<path class="${css.glyph}" transform="translate(6.500 6.500) scale(.79)" d="${ROAD_GLYPHS[kind]}"/></svg>`;
