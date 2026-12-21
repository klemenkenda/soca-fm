// A flow diagram (Sankey): what a band carries is its width. One colour; the names say what is what.
import { useState } from 'react';

import css from './ops.module.css';
import { layout, NODE_W, type FlowLink, type FlowNode } from './flowLayout';

const W = 1040;
const H = 460;
const TOP = 26; // the headings of the columns
const LABEL = 150; // room for the names of the last column, which stand to its right

export function Sankey({
  nodes,
  links,
  heads,
  nameOf,
  say,
  label,
}: {
  nodes: FlowNode[];
  links: FlowLink[];
  heads: string[];
  nameOf: (id: string) => string;
  say: (records: number) => string;
  label: string;
}) {
  const [hot, setHot] = useState<string | null>(null); // a node's id, or a band's "a>b"
  const { boxes, bands, step, height } = layout(nodes, links, W - LABEL, H);
  const lit = (key: string, source: string, target: string) => hot === key || hot === source || hot === target;
  const told = hot
    ? hot.includes('>')
      ? (() => {
          const band = bands.find((b) => b.key === hot);
          return band ? `${nameOf(band.source)} → ${nameOf(band.target)}: ${say(band.records)}` : '';
        })()
      : (() => {
          const box = boxes.find((b) => b.id === hot);
          return box ? `${nameOf(box.id)}: ${say(box.records)}` : '';
        })()
    : '';
  return (
    <figure className={css.flow}>
      <div className={css.flowScroll}>
        <svg viewBox={`0 0 ${W} ${height + TOP + 8}`} role="img" aria-label={label} className={css.flowSvg}>
          {heads.map((head, c) => (
            <text key={head} x={c * step} y={12} className={css.flowHead}>
              {head}
            </text>
          ))}
          <g transform={`translate(0 ${TOP})`}>
            {bands.map((b) => (
              <path
                key={b.key}
                d={b.path}
                className={css.flowBand}
                data-lit={lit(b.key, b.source, b.target) || undefined}
                data-dim={(hot !== null && !lit(b.key, b.source, b.target)) || undefined}
                onPointerEnter={() => setHot(b.key)}
                onPointerLeave={() => setHot(null)}
              >
                <title>{`${nameOf(b.source)} → ${nameOf(b.target)}: ${say(b.records)}`}</title>
              </path>
            ))}
            {boxes.map((b) => (
              <g
                key={b.id}
                tabIndex={0}
                className={css.flowNode}
                onPointerEnter={() => setHot(b.id)}
                onPointerLeave={() => setHot(null)}
                onFocus={() => setHot(b.id)}
                onBlur={() => setHot(null)}
              >
                <title>{`${nameOf(b.id)}: ${say(b.records)}`}</title>
                {/* a hit area larger than the mark */}
                <rect x={b.x - 4} y={b.y - 3} width={NODE_W + 8 + 140} height={Math.max(b.h + 6, 22)} fill="transparent" />
                <rect x={b.x} y={b.y} width={NODE_W} height={b.h} rx={2} className={css.flowBox} />
                <text x={b.x + NODE_W + 6} y={b.y + Math.min(b.h / 2, 16) + 4} className={css.flowName}>
                  {nameOf(b.id)}
                  <tspan className={css.flowCount} dx={6}>
                    {say(b.records)}
                  </tspan>
                </text>
              </g>
            ))}
          </g>
        </svg>
      </div>
      <figcaption className={css.flowTold} aria-live="polite">
        {told || '\u00a0'}
      </figcaption>
    </figure>
  );
}
