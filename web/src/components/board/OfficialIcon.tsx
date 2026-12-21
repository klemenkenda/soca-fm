import css from './official.module.css';
import { GLYPHS } from './marks';
import type { OfficialHazard, Severity } from './official';

/** On a grid of 24, drawn as lines. */
const PATHS: Record<OfficialHazard, string> = {
  wind: 'M3 9h11a3 3 0 1 0-3-3M3 13h15a3 3 0 1 1-3 3M3 17h7a2 2 0 1 1-2 2',
  rain: 'M6 13a4 4 0 0 1 .5-7.900A6 6 0 0 1 17.500 6.500a3.500 3.500 0 0 1 .5 6.500ZM8 16.500l-1.500 4M12.500 16.500l-1.500 4M17 16.500l-1.500 4',
  snow: 'M12 2.500v19M3.800 7.250l16.400 9.500M20.200 7.250l-16.400 9.500M9.500 4l2.500 2.500L14.500 4M9.500 20l2.500-2.500 2.500 2.500',
  thunderstorm: GLYPHS.nature,
  heat: 'M8 12a4 4 0 1 0 8 0 4 4 0 0 0-8 0ZM12 2.500v2.500M12 19v2.500M2.500 12H5M19 12h2.500M5.300 5.300 7 7M17 17l1.700 1.700M18.700 5.300 17 7M7 17l-1.700 1.700',
  cold: 'M10 14.500V5a2 2 0 1 1 4 0v9.500a4 4 0 1 1-4 0ZM12 17v1M17.500 5.500h3M17.500 9.500h3',
  avalanche: 'M2 20.500 9.500 4l12 16.500ZM7.500 9l2 2 2-1.500 2 2M11 17h.1M14.500 17.500h.1M12.500 14h.1',
  coast: 'M2 8c3.300-3.500 6.700 3.500 10 0s6.700 3.500 10 0M2 13.500c3.300-3.500 6.700 3.500 10 0s6.700 3.500 10 0M2 19c3.300-3.500 6.700 3.500 10 0s6.700 3.500 10 0',
  fire: GLYPHS.fire,
  flood: GLYPHS.flood,
  other: 'M12 4v10M12 19v.2',
};

/** ARSO's warnings have a shape of their own, a square: our own are triangles, events are discs. Its colour is ARSO's;
 * a broken outline without filling is one that has not begun. */
export function OfficialIcon({ hazard, severity, announced }: { hazard: OfficialHazard; severity: Severity; announced: boolean }) {
  return (
    <span className={css.official} data-severity={severity} data-announced={announced || undefined}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d={PATHS[hazard]} />
      </svg>
    </span>
  );
}
