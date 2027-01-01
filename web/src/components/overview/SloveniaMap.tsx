// The overview's map: the country's outline, its municipalities and rivers, and one layer of data
// on top, either stations coloured by their newest value or a grid of event counts. A hover names
// the mark; a station opens its series.
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { alertSvg, levelClass } from '../alerts/AlertIcon';
import type { Glyph } from '../alerts/kinds';
import { useGo } from '../Link';
import type { MapBase } from '../../api/queries';
import { BOX, HEIGHT, inBox, pathOf, project, WIDTH } from './geo';
import css from './overview.module.css';

export interface Station {
  key: number;
  lon: number;
  lat: number;
  colour: string;
  /** what a hover says */
  tip: ReactNode;
  href?: string;
  /** drawn as a bar of this height (0 to 1 of the scale) instead of a dot */
  bar?: number;
  /** a sign on a disc instead of a dot: lines on a grid of 24 */
  glyph?: string;
  /** an open alert: drawn with the icon that it has in the lists */
  alert?: { glyph: Glyph; level: string };
  /** the radius of this dot, where it says something (an earthquake) */
  r?: number;
}

/** The tallest bar, in map units (the map is 1000 wide). */
export const BAR_MAX = 64;
const BAR_W = 15;
/** The size of the icon of an alert, in map units. */
const ALERT = 36;

export interface Cell {
  lon: number;
  lat: number;
  colour: string;
  tip: ReactNode;
}

interface Props {
  base: MapBase | undefined;
  stations?: Station[];
  cells?: Cell[];
  cellDeg?: number;
  label: string;
  /** the radius of a dot in map units: larger on a map that is drawn small */
  dot?: number;
}

export function SloveniaMap({ base, stations = [], cells = [], cellDeg = 0.05, label, dot = 8 }: Props) {
  const { t } = useTranslation();
  const navigate = useGo();
  const [tip, setTip] = useState<{ x: number; y: number; body: ReactNode } | null>(null);
  const show = (x: number, y: number, body: ReactNode) => setTip({ x: (100 * x) / WIDTH, y: (100 * y) / HEIGHT, body });

  return (
    <div className={css.map}>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={label} onMouseLeave={() => setTip(null)}>
        {base?.country && <path className={css.land} d={pathOf(base.country)} />}
        {base?.municipalities.map((m) => (
          <path key={m.entity_id} className={css.municipality} d={pathOf(m.geometry)} />
        ))}
        {base?.rivers.map((r) => (
          <path key={r.entity_id} className={css.river} d={pathOf(r.geometry)} />
        ))}
        {base?.country && <path className={css.edge} d={pathOf(base.country)} />}

        {cells
          .filter((c) => inBox(c.lon, c.lat))
          .map((c) => {
            const [x, y] = project(c.lon, c.lat + cellDeg);
            const [x2, y2] = project(c.lon + cellDeg, c.lat);
            return (
              <rect
                key={`${c.lon},${c.lat}`}
                className={css.cell}
                x={x}
                y={y}
                width={x2 - x}
                height={y2 - y}
                fill={c.colour}
                onMouseEnter={() => show((x + x2) / 2, y, c.tip)}
              />
            );
          })}

        {stations
          .filter((s) => inBox(s.lon, s.lat))
          .map((s) => {
            const [x, y] = project(s.lon, s.lat);
            return (
              <g
                key={s.key}
                className={css.station}
                onMouseEnter={() => show(x, y, s.tip)}
                onClick={() => s.href && navigate(s.href)}
              >
                <circle cx={x} cy={y} r={Math.max(14, s.r ?? 0)} className={css.hit} />
                {s.alert ? (
                  <g
                    className={levelClass(s.alert.level)}
                    data-alert={s.alert.level}
                    transform={`translate(${x - ALERT / 2} ${y - ALERT / 2})`}
                    dangerouslySetInnerHTML={{ __html: alertSvg('hazard', s.alert.glyph, ALERT) }}
                  />
                ) : s.glyph ? (
                  <>
                    <circle cx={x} cy={y} r={14} fill={s.colour} />
                    <path className={css.sign} transform={`translate(${x - 9.6} ${y - 9.6}) scale(.8)`} d={s.glyph} />
                  </>
                ) : s.bar === undefined ? (
                  <circle cx={x} cy={y} r={s.r ?? dot} fill={s.colour} />
                ) : s.bar <= 0 ? (
                  <circle cx={x} cy={y} r={2.5} className={css.zero} />
                ) : (
                  <rect
                    className={css.bar}
                    x={x - BAR_W / 2}
                    y={y - 3 - BAR_MAX * Math.min(1.15, s.bar)}
                    width={BAR_W}
                    height={3 + BAR_MAX * Math.min(1.15, s.bar)}
                    rx={3}
                    fill={s.colour}
                  />
                )}
              </g>
            );
          })}
      </svg>
      {tip && (
        <div className={css.tip} style={{ left: `${tip.x}%`, top: `${tip.y}%` }} role="status">
          {tip.body}
        </div>
      )}
      {!base && <p className={css.mapWait}>{t('state.loading')}</p>}
      <span className={css.srOnly}>{t('overview.mapBox', { w: BOX.west, e: BOX.east })}</span>
    </div>
  );
}
