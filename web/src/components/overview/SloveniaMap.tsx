// The overview's map: the country's outline, its municipalities and rivers, and one layer of data
// on top, either stations coloured by their newest value or a grid of event counts. A hover names
// the mark; a station opens its series.
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';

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
}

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
}

export function SloveniaMap({ base, stations = [], cells = [], cellDeg = 0.05, label }: Props) {
  const { t } = useTranslation();
  const navigate = useNavigate();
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
                <circle cx={x} cy={y} r={14} className={css.hit} />
                <circle cx={x} cy={y} r={6.5} fill={s.colour} />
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
