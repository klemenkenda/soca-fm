// The picture on the card of a dashboard. It asks the API for nothing: a visitor has 60 requests a minute, and pages
// drawn small took more than half of them. The pages that are worth a look have a photograph of themselves in `cards`
// (how they are made: scripts/cards.mjs); any other, and every one that somebody makes, is drawn from where its widgets stand.
import { useTranslation } from 'react-i18next';

import type { DashboardCard } from '../api/queries';
import css from './gallery.module.css';

const taken = import.meta.glob<string>('./cards/*.webp', { eager: true, query: '?url', import: 'default' });

/** Photographed with invented values, as the real ones are not for everybody or the page was not in use yet: the picture says so. */
const INVENTED = new Set(['power-grid', 'buoy-vida', 'kostanjevica']);

type Tile = DashboardCard['tiles'][number];

/** What a tile shows, by the type of its widget; anything else is a scene. */
const CURVES = new Set(['timeseries', 'heat_calendar']);
const LISTS = new Set(['alert_list', 'official_warnings', 'table', 'ranking', 'exposure_ranking', 'exposure_buildings', 'text']);
const MAPS = new Set(['map', 'exposure_map']);
/** Slovenia with a few corners, 100 wide and 66 high. */
const COUNTRY = '9,64 7,63 6,61 11,60 12,59 10,58 14,58 17,56 13,51 7,48 6,46 8,40 5,41 3,39 9,31 3,29 1,30 0,26 7,20 10,20 11,16 22,18 25,20 33,19 36,20 37,23 38,20 41,19 42,17 45,17 47,12 49,11 50,12 52,10 64,10 66,12 69,8 77,7 83,10 82,2 89,0 93,2 92,6 95,8 94,11 100,18 94,15 90,17 91,22 84,22 84,24 82,26 76,28 75,30 71,30 69,33 70,35 74,38 72,44 73,46 71,48 68,46 59,52 61,54 62,52 62,54 62,53 63,55 59,57 60,60 63,63 62,64 59,64 56,66 49,61 48,63 45,64 44,62 41,61 41,58 37,54 35,60 30,63 27,62 26,63 22,63 20,61 18,62 19,64 16,65 13,64';
const NUMBERS = new Set(['stat', 'indicator', 'exposure_summary']);

/** As on the page: twelve columns, rows of 64 with a gap of 16, on a screen of 1280 x 800. */
const [W, H, EDGE, GAP, ROW] = [1280, 800, 24, 16, 64];
const COLUMN = (W - 2 * EDGE + GAP) / 12;

function Drawn({ type, x, y, w, h }: Tile) {
  const [left, top] = [EDGE + x * COLUMN, EDGE + y * (ROW + GAP)];
  const [wide, high] = [w * COLUMN - GAP, h * (ROW + GAP) - GAP];
  const [l, t, r, b] = [left + 24, top + 60, left + wide - 24, top + high - 24];
  const kind = CURVES.has(type) ? 'curve' : LISTS.has(type) ? 'list' : NUMBERS.has(type) ? 'number' : MAPS.has(type) ? 'map' : 'scene';
  const at = (u: number, v: number) => `${(l + u * (r - l)).toFixed(0)} ${(b - v * (b - t)).toFixed(0)}`;
  const size = Math.min((r - l) / 100, (b - t) / 66);
  const rows = Math.max(1, Math.min(7, Math.floor((b - t) / 44)));
  return (
    <g data-kind={kind}>
      <rect className={css.tile} x={left} y={top} width={wide} height={high} rx="14" />
      <path className={css.head} d={`M${l} ${top + 32}h${Math.min(200, (r - l) / 2)}`} />
      {b - t > 20 && kind === 'curve' && (
        <path className={css.curve} d={`M${at(0, 0.35)}C${at(0.15, 0.4)} ${at(0.2, 0.9)} ${at(0.35, 0.8)}S${at(0.55, 0.15)} ${at(0.7, 0.3)}S${at(0.9, 0.75)} ${at(1, 0.65)}`} />
      )}
      {b - t > 20 && kind === 'list' && (
        <path className={css.rows} d={Array.from({ length: rows }, (_, i) => `M${l} ${t + 22 + i * 44}h${((r - l) * (0.95 - 0.11 * i)).toFixed(0)}`).join('')} />
      )}
      {kind === 'number' && <rect className={css.number} x={l} y={top + 56} width={Math.min(150, r - l)} height={Math.max(8, Math.min(52, high - 72))} rx="8" />}
      {b - t > 130 && kind === 'number' && (
        <path className={css.rows} d={Array.from({ length: Math.min(5, Math.floor((b - t - 70) / 44)) }, (_, i) => `M${l} ${t + 92 + i * 44}h${((r - l) * (0.9 - 0.13 * i)).toFixed(0)}`).join('')} />
      )}
      {b - t > 20 && kind === 'map' && <polygon className={css.land} points={COUNTRY} transform={`translate(${((l + r) / 2 - 50 * size).toFixed(0)} ${t}) scale(${size.toFixed(2)})`} />}
      {b - t > 20 && kind === 'scene' && <path className={css.scene} d={`M${at(0, 0)}V${t + (b - t) * 0.6}L${at(0.25, 0.75)} ${at(0.42, 0.5)} ${at(0.68, 0.95)} ${at(1, 0.45)}V${b}Z`} />}
    </g>
  );
}

export function Picture({ slug, tiles = [] }: { slug: string; tiles?: readonly Tile[] }) {
  const { t } = useTranslation();
  const photograph = taken[`./cards/${slug}.webp`];
  return (
    <div className={css.picture} aria-hidden="true">
      {photograph ? (
        <>
          <img src={photograph} alt="" width={640} height={400} loading="lazy" decoding="async" />
          {INVENTED.has(slug) && <span className={css.example}>{t('dashboard.example')}</span>}
        </>
      ) : (
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMin slice">
          {tiles
            .filter((p) => EDGE + p.y * (ROW + GAP) < H)
            .map((p) => (
              <Drawn key={`${p.x} ${p.y}`} {...p} />
            ))}
        </svg>
      )}
    </div>
  );
}
