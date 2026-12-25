// The rows of missing data (D-204), on the page in Operations, at a source and at a place: a source opens to its
// places, a cell to the smaller units in it. The words come with them, not with the first load.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { type MissingUnit, type OpsMissingRow, useOpsMissingOf } from '../../api/queries';
import { ageSeconds, formatNumber, locale, plainCode } from '../../format';
import { useNow } from '../../hooks';
import i18n from '../../i18n';
import en from '../../i18n/locales/missing/en.json';
import sl from '../../i18n/locales/missing/sl.json';
import { Answer } from '../states';
import css from './missing.module.css';
import { type Cell, type CellUnit, type Level, MissingStrip, cellName, levelOf, shareText } from './MissingStrip';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { opsMissing: words }, true, false);

const NEARER: Partial<Record<MissingUnit, MissingUnit>> = { year: 'month', month: 'day', week: 'day' };
/** Days are kept for so long; before that a month is the smallest unit. */
const DAYS_KEPT = 400;

/** The day after the last one of a cell. */
export function endOf(start: string, unit: MissingUnit): string {
  const d = new Date(`${start}T00:00:00Z`);
  if (unit === 'year') d.setUTCFullYear(d.getUTCFullYear() + 1);
  else if (unit === 'month') d.setUTCMonth(d.getUTCMonth() + 1);
  else d.setUTCDate(d.getUTCDate() + (unit === 'week' ? 7 : 1));
  return d.toISOString().slice(0, 10);
}

export function useSourceName() {
  const { t } = useTranslation();
  // one that has no name yet is told by its code: the titles of the registry are long and in one language
  const said = (key: string) => {
    const text: unknown = t(`opsMissing.${key}`, { defaultValue: '', returnObjects: true });
    return typeof text === 'string' ? text : ''; // the names of the feeds of a source, not its own
  };
  return (r: { source: string; feed: string; place_name?: string | null }) => {
    const own = said(`source.${r.source}${r.feed && `.${r.feed}`}`);
    if (own) return own;
    const source = r.feed && r.place_name ? said(`source.${r.source}`) : '';
    if (!source || !r.place_name) return plainCode(r.feed ? `${r.source}: ${r.feed}` : r.source);
    const end = / \([^)]*\)$/.exec(r.place_name)?.[0]; // "(NLZOH)" is said once
    const place = end && source.endsWith(end) ? r.place_name.slice(0, -end.length) : r.place_name;
    const part = said(`part.${r.source}.${r.feed}`); // two feeds of one place
    return `${source}: ${place}${part && ` (${part})`}`;
  };
}

export function Axis({ starts, unit }: { starts: string[]; unit: CellUnit }) {
  const { i18n } = useTranslation();
  const picks = [...new Set([0, 0.25, 0.5, 0.75, 1].map((x) => Math.round(x * (starts.length - 1))))];
  const short = (s: string) =>
    unit === 'year' ? s.slice(0, 4)
      : unit === 'hour' ? new Intl.DateTimeFormat(locale(i18n.language), { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Europe/Ljubljana' }).format(new Date(s))
      : new Intl.DateTimeFormat(locale(i18n.language), { month: 'short', timeZone: 'UTC', ...(unit === 'day' ? { day: 'numeric' } : { year: 'numeric' }) }).format(new Date(s));
  return (
    <div className={css.row} data-sub aria-hidden="true">
      <span />
      <div className={`${css.axis} ${css.strip}`}>{picks.map((i) => <span key={i}>{short(starts[i]!)}</span>)}</div>
    </div>
  );
}

export function Share({ missing, due, children }: { missing: number; due: number; children?: React.ReactNode }) {
  const { t, i18n } = useTranslation();
  return (
    <span className={css.told}>
      {due > 0 && t('opsMissing.share', { share: shareText(missing, due, i18n.language, t('opsMissing.under1')) })}
      {children && <small>{children}</small>}
    </span>
  );
}

export function MissingRow({ row, name, starts, unit, open, onToggle }: {
  row: OpsMissingRow; name: string; starts: string[]; unit: MissingUnit; open: boolean; onToggle: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [cell, setCell] = useState<string>();
  const short = Math.max(0, ...row.cells.map((c) => c.short));
  const toggle = () => {
    setCell(undefined);
    onToggle();
  };
  const nearer = (start: string) => {
    if (!NEARER[unit]) return;
    setCell(start);
    if (!open) onToggle();
  };
  return (
    <>
      <div className={css.row}>
        {row.first == null ? <span className={css.empty}>{name}</span> : (
          <button type="button" className={css.name} aria-expanded={open} onClick={toggle} title={t(open ? 'opsMissing.close' : 'opsMissing.open', { name })}>
            {name}
          </button>
        )}
        {row.first == null ? <span className={css.none}>{t('opsMissing.nothingYet')}</span>
          : <MissingStrip starts={starts} cells={row.cells} unit={unit} label={name} onNearer={NEARER[unit] ? nearer : undefined} />}
        <Share missing={row.missing} due={row.due}>{short > 0 && t('opsMissing.series', { count: short })}</Share>
        {row.fetching && (
          <p className={css.fetching}>
            <Link to="/ops/history">{t(row.fetching.paused ? 'opsMissing.paused' : 'opsMissing.fetching')}</Link>{': '}
            {t('opsMissing.parts', { n: formatNumber(row.fetching.missing, i18n.language, 0), all: formatNumber(row.fetching.total, i18n.language, 0) })}
          </p>
        )}
      </div>
      {open && <Inside key={`${unit}:${cell}`} row={row} name={name} starts={starts} unit={unit} cell={cell} onBack={() => setCell(undefined)} />}
    </>
  );
}

/** A place without a gap in a cell: nothing is missing, unless nothing of the source was due then. */
function gapless(cells: Cell[], start: string): Level {
  const level = levelOf(cells.find((c) => c.start === start));
  return level === 'wait' || level === 'off' ? level : 'ok';
}

/** The places of a source; with a cell chosen only that one, in its smaller units. */
function Inside({ row, name, starts, unit, cell, onBack }: {
  row: OpsMissingRow; name: string; starts: string[]; unit: MissingUnit; cell?: string; onBack: () => void;
}) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow(60_000);
  const until = endOf(cell ?? starts.at(-1)!, unit);
  const old = cell != null && ageSeconds(cell, now) > DAYS_KEPT * 86400;
  const smaller = cell == null ? unit : old ? 'month' : NEARER[unit]!;
  const detail = useOpsMissingOf(row.source, row.feed, smaller, cell ?? starts[0]!, until);
  const time = (h: number) => (h < 72 ? t('opsMissing.hours', { n: formatNumber(h, lang, 0) }) : t('opsMissing.days', { n: formatNumber(h / 24, lang, 0) }));
  return (
    <div className={css.inside}>
      {row.delay_from && <p className={css.note}>{t(`opsMissing.delay.${row.delay_from}`, { time: time(row.delay_h ?? 0) })}</p>}
      {cell && (
        <p className={css.note}>
          <b>{cellName(cell, unit, lang)}.</b> {t(`opsMissing.each.${smaller}`)}{' '}
          <button type="button" onClick={onBack}>{t('opsMissing.back')}</button>
        </p>
      )}
      <Answer query={detail}>
        {(data) => (
          <>
            {cell && (
              <>
                <Axis starts={data.starts} unit={data.unit} />
                <div className={css.row} data-sub>
                  <span className={css.place}>{name}</span>
                  <MissingStrip starts={data.starts} cells={data.cells} unit={data.unit} label={name} />
                </div>
              </>
            )}
            <p className={css.note}>
              {data.n_places === 0 ? t('opsMissing.noPlaces')
                : data.n_places > data.places.length ? t('opsMissing.places', { shown: data.places.length, all: formatNumber(data.n_places, lang, 0) })
                  : t('opsMissing.placesAll', { count: data.n_places })}
            </p>
            {data.places.map((p) => (
              <div key={p.place ?? p.name} className={css.row} data-sub>
                <span className={css.place}>{p.place == null ? p.name : <Link to={`/entities/${p.place}`}>{p.name}</Link>}</span>
                <MissingStrip starts={data.starts} cells={p.cells} unit={data.unit} label={p.name} single absent={(start) => gapless(data.cells, start)} />
                <span className={css.told}><small>{t('opsMissing.series', { count: p.series })}</small></span>
              </div>
            ))}
          </>
        )}
      </Answer>
    </div>
  );
}
