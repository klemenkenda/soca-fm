// The catalogue's graph: columns from a field through a quantity and a source to the variables,
// with a band between neighbours for every path the series take. Nodes and bands wear the colour
// of their field's family; every node also says its name. A node narrows the catalogue to itself,
// a second click lets go. The bands are drawn from the same numbers the nodes show.
import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';

import type { CatalogueGroup, CatalogueVariable } from '../../api/queries';
import { formatCompact, formatNumber } from '../../format';
import css from './catalogue.module.css';
import { colourOf, familyOf } from './fields';

export type Dim = 'domain' | 'quantity' | 'source' | 'variable';
export type Selection = Partial<Record<Dim, string>>;

const NODE_H = 38;
const GAP = 8;
const HEAD = 34;
const COL_GAP = 80;
const COL_MAX = 18;

interface Node {
  key: string;
  label: string;
  n: number;
  /** the domain that holds most of its series: its colour */
  domain: string;
}

interface Band {
  from: Dim;
  a: string;
  to: Dim;
  b: string;
  n: number;
  domain: string;
}

interface Props {
  groups: CatalogueGroup[];
  variables?: CatalogueVariable[] | null;
  nVariables?: number | null;
  selection: Selection;
  label: (dim: Dim, key: string) => string;
  onPick: (dim: Dim, key: string) => void;
}

const fits = (g: CatalogueGroup, sel: Selection, skip: Dim) =>
  (['domain', 'quantity', 'source'] as const).every((d) => d === skip || !sel[d] || g[d] === sel[d]);

export function Flow({ groups, variables, nVariables, selection, label, onPick }: Props) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(960);
  const [hot, setHot] = useState<{ dim: Dim; key: string } | null>(null);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return; // old browsers and tests keep the first width
    const seen = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width));
    seen.observe(el);
    return () => seen.disconnect();
  }, []);

  const dims: Dim[] =
    selection.source && variables ? ['domain', 'quantity', 'source', 'variable'] : ['domain', 'quantity', 'source'];
  const sourceDomain = groups.find((g) => g.source === selection.source)?.domain ?? '';

  const columns = useMemo(() => {
    const out = new Map<Dim, { nodes: Node[]; more: number }>();
    for (const dim of ['domain', 'quantity', 'source'] as const) {
      const by = new Map<string, number>();
      const domains = new Map<string, Map<string, number>>();
      for (const g of groups)
        if (fits(g, selection, dim)) {
          by.set(g[dim], (by.get(g[dim]) ?? 0) + g.n_series);
          const d = domains.get(g[dim]) ?? new Map<string, number>();
          d.set(g.domain, (d.get(g.domain) ?? 0) + g.n_series);
          domains.set(g[dim], d);
        }
      const main = (key: string) => [...(domains.get(key) ?? [])].sort((p, q) => q[1] - p[1])[0]?.[0] ?? '';
      const all = [...by.entries()].sort((p, q) => q[1] - p[1]);
      const shown = all.filter(([key], i) => i < COL_MAX || key === selection[dim]);
      out.set(dim, {
        nodes: shown.map(([key, n]) => ({ key, n, label: label(dim, key), domain: main(key) })),
        more: all.length - shown.length,
      });
    }
    if (variables) {
      const shown = variables.slice(0, COL_MAX);
      out.set('variable', {
        nodes: shown.map((v) => ({
          key: v.variable,
          n: v.n_series,
          label: label('variable', v.variable),
          domain: sourceDomain,
        })),
        more: (nVariables ?? variables.length) - shown.length,
      });
    }
    return out;
  }, [groups, variables, nVariables, selection, label, sourceDomain]);

  const colW = (width - COL_GAP * (dims.length - 1)) / dims.length;
  const x = (i: number) => i * (colW + COL_GAP);
  const y = (i: number) => HEAD + i * (NODE_H + GAP) + NODE_H / 2;
  const index = (dim: Dim, key: string) => columns.get(dim)?.nodes.findIndex((n) => n.key === key) ?? -1;

  // bands between neighbouring columns, from the groups that pass every choice made
  const bands = useMemo(() => {
    const out: Band[] = [];
    const chosen = groups.filter((g) => fits(g, selection, 'variable'));
    for (const [from, to] of [
      ['domain', 'quantity'],
      ['quantity', 'source'],
    ] as const) {
      const agg = new Map<string, Band>();
      for (const g of chosen) {
        const k = `${g[from]}\u0000${g[to]}`;
        // a band wears its domain's colour; between a quantity and a source, the source's
        const band = agg.get(k) ?? { from, a: g[from], to, b: g[to], n: 0, domain: g.domain };
        band.n += g.n_series;
        agg.set(k, band);
      }
      out.push(...agg.values());
    }
    if (selection.source && variables)
      for (const v of variables.slice(0, COL_MAX))
        out.push({
          from: 'source',
          a: selection.source,
          to: 'variable',
          b: v.variable,
          n: v.n_series,
          domain: sourceDomain,
        });
    return out;
  }, [groups, selection, variables, sourceDomain]);

  const rows = Math.max(
    ...dims.map((d) => (columns.get(d)?.nodes.length ?? 0) + ((columns.get(d)?.more ?? 0) > 0 ? 1 : 0)),
    1,
  );
  const height = HEAD + rows * (NODE_H + GAP);
  const maxBand = Math.max(...bands.map((b) => b.n), 1);
  const lit = (b: Band) =>
    hot ? (b.from === hot.dim && b.a === hot.key) || (b.to === hot.dim && b.b === hot.key) : false;
  const anyChoice = Object.values(selection).some(Boolean);

  return (
    <div className={css.flow} ref={box} style={{ height }}>
      <svg className={css.bands} width={width} height={height} aria-hidden="true">
        {bands.map((b) => {
          const i = dims.indexOf(b.from);
          const ia = index(b.from, b.a);
          const ib = index(b.to, b.b);
          if (i < 0 || ia < 0 || ib < 0) return null;
          const x1 = x(i) + colW;
          const x2 = x(i + 1);
          const m = (x1 + x2) / 2;
          const w = 1.5 + 12 * Math.sqrt(b.n / maxBand);
          return (
            <path
              key={`${b.from}${b.a}${b.to}${b.b}`}
              d={`M${x1},${y(ia)} C${m},${y(ia)} ${m},${y(ib)} ${x2},${y(ib)}`}
              strokeWidth={w}
              stroke={colourOf(familyOf(b.domain))}
              data-lit={lit(b) || undefined}
              data-dim={hot && !lit(b) ? true : undefined}
            />
          );
        })}
      </svg>
      {dims.map((dim, i) => {
        const column = columns.get(dim);
        const max = Math.max(...(column?.nodes.map((n) => n.n) ?? [1]), 1);
        return (
          <div
            key={dim}
            className={css.column}
            style={{ left: x(i), width: colW }}
            role="group"
            aria-label={t(`catalogue.dim.${dim}`)}
          >
            <h3 className={css.columnHead}>{t(`catalogue.dim.${dim}`)}</h3>
            {column?.nodes.map((node) => {
              const on = selection[dim] === node.key;
              return (
                <button
                  key={node.key}
                  type="button"
                  className={css.node}
                  style={{ '--c': colourOf(familyOf(node.domain)) } as CSSProperties}
                  aria-pressed={on}
                  data-off={selection[dim] && !on ? true : undefined}
                  title={t('catalogue.nodeTitle', { label: node.label, count: node.n, n: formatNumber(node.n, lang) })}
                  onClick={() => onPick(dim, node.key)}
                  onMouseEnter={() => setHot({ dim, key: node.key })}
                  onMouseLeave={() => setHot(null)}
                  onFocus={() => setHot({ dim, key: node.key })}
                  onBlur={() => setHot(null)}
                >
                  <span className={css.fill} style={{ width: `${(100 * node.n) / max}%` }} />
                  <span className={css.nodeLabel}>{node.label}</span>
                  <span className={css.nodeCount}>{formatCompact(node.n, lang)}</span>
                </button>
              );
            })}
            {(column?.more ?? 0) > 0 && (
              <p className={css.more}>
                {t('catalogue.moreNodes', { count: column?.more ?? 0, n: formatNumber(column?.more ?? 0, lang) })}
              </p>
            )}
          </div>
        );
      })}
      {!anyChoice && <span className={css.srOnly}>{t('catalogue.flowHint')}</span>}
    </div>
  );
}

/** The families with their colours and how many series each holds: the key to the graph. */
export function Legend({ groups }: { groups: CatalogueGroup[] }) {
  const { t, i18n } = useTranslation();
  const by = new Map<string, number>();
  for (const g of groups) by.set(familyOf(g.domain), (by.get(familyOf(g.domain)) ?? 0) + g.n_series);
  const rows = [...by.entries()].sort((p, q) => q[1] - p[1]);
  return (
    <ul className={css.legend} aria-label={t('catalogue.legend')}>
      {rows.map(([family, n]) => (
        <li key={family} style={{ '--c': `var(--field-${family})` } as CSSProperties}>
          <span className={css.swatch} aria-hidden="true" />
          {t(`field.${family}`)}
          <span className={css.legendCount}>{formatCompact(n, i18n.language)}</span>
        </li>
      ))}
    </ul>
  );
}
