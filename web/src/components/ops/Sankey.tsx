// A flow diagram (Sankey): what a band carries is its width, its colour the field of the source the
// records come from. The colours are named in the legend above; every node is named beside it.
import { useState } from 'react';

import css from './ops.module.css';
import { layout, NODE_W, type FlowLink, type FlowNode } from './flowLayout';

const W = 1040;
const H = 460;
const TOP = 26; // the headings of the columns
const LABEL = 150; // room for the names of the last column, which stand to its right

export type Legend = { key: string; name: string; colour: string };

export function Sankey({
  nodes,
  links,
  heads,
  legend,
  guessed,
  nameOf,
  say,
  label,
}: {
  nodes: FlowNode[];
  links: FlowLink[]; // `group` is a key of the legend
  heads: string[];
  legend: Legend[];
  guessed?: string; // the id of a node whose records are a guess: drawn hatched
  nameOf: (id: string) => string;
  say: (records: number) => string;
  label: string;
}) {
  const [hot, setHot] = useState<string | null>(null); // a node's id, a band's key, or "group:<key>"
  const { boxes, bands, step, height } = layout(nodes, links, W - LABEL, H);
  const colour = new Map(legend.map((l) => [l.key, l.colour]));
  const name = new Map(legend.map((l) => [l.key, l.name]));
  const lit = (b: (typeof bands)[number]) =>
    hot === b.key || hot === b.source || hot === b.target || hot === `group:${b.group}`;
  const tell = (b: (typeof bands)[number]) =>
    `${name.get(b.group ?? '') ?? ''}: ${nameOf(b.source)} → ${nameOf(b.target)}: ${say(b.records)}`;
  const band = hot ? bands.find((b) => b.key === hot) : undefined;
  const box = hot ? boxes.find((b) => b.id === hot) : undefined;
  const told = band ? tell(band) : box ? `${nameOf(box.id)}: ${say(box.records)}` : '';
  return (
    <figure className={css.flow}>
      <ul className={css.flowLegend}>
        {legend.map((l) => (
          <li
            key={l.key}
            onPointerEnter={() => setHot(`group:${l.key}`)}
            onPointerLeave={() => setHot(null)}
          >
            <span className={css.flowSwatch} style={{ background: l.colour }} />
            {l.name}
          </li>
        ))}
      </ul>
      <div className={css.flowScroll}>
        <svg viewBox={`0 0 ${W} ${height + TOP + 8}`} role="img" aria-label={label} className={css.flowSvg}>
          <defs>
            <pattern id="flow-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="6" height="6" className={css.flowHatchGround} />
              <rect width="2.5" height="6" className={css.flowHatchLine} />
            </pattern>
            <mask id="flow-hatch-mask">
              <rect width={W} height={height + TOP + 8} fill="url(#flow-hatch-white)" />
            </mask>
            <pattern
              id="flow-hatch-white"
              width="6"
              height="6"
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <rect width="6" height="6" fill="#555" />
              <rect width="3" height="6" fill="#fff" />
            </pattern>
          </defs>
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
                style={{ fill: colour.get(b.group ?? '') }}
                mask={b.target === guessed ? 'url(#flow-hatch-mask)' : undefined}
                data-lit={lit(b) || undefined}
                data-dim={(hot !== null && !lit(b)) || undefined}
                onPointerEnter={() => setHot(b.key)}
                onPointerLeave={() => setHot(null)}
              >
                <title>{tell(b)}</title>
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
                <rect
                  x={b.x}
                  y={b.y}
                  width={NODE_W}
                  height={b.h}
                  rx={2}
                  className={css.flowBox}
                  fill={b.id === guessed ? 'url(#flow-hatch)' : undefined}
                />
                <text x={b.x + NODE_W + 6} y={b.y + Math.min(b.h / 2, 16) + 4} className={css.flowName}>
                  {nameOf(b.id)}
                  <tspan className={css.flowCount} dx={6}>
                    {b.id === guessed ? '≈ ' : ''}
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
