// Whoever the data is from is named wherever it is shown: the API sends the list with each answer.
import type { TFunction } from 'i18next';
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../api/client';
import rules from '../sourceNotes.json';
import css from './Attribution.module.css';

/** Only web addresses become links: the text comes from data. */
function webAddress(url: string | null | undefined): string | undefined {
  return url && /^https?:\/\//i.test(url) ? url : undefined;
}

/** Whom to name. The words "Data sources" are before it already, so a provider's own "Vir:", "Fonte:", "Datenquelle:" or "Source:" is left out. */
export function creditOf(credit: { attribution?: string | null; title?: string; publisher?: string | null }): string {
  return (credit.attribution ?? credit.publisher ?? credit.title ?? '').replace(/^\s*(viri?|fonte|datenquelle|sources?)\s*:\s*/i, '');
}

/** The same, in the language of the page where the words are ours: a publisher that names itself is named as it wants. */
const creditIn = (t: TFunction, credit: Credits[number]): string => t(`attribution.ours.${credit.source}`, { defaultValue: creditOf(credit) });

/** The name of a licence without its explanation, which the page Data and licences has in full. */
export function shortLicence(licence: string): string {
  const named = /^CC[ -](?:BY(?:-[A-Z]{2})*|0)(?: \d\.\d)?/.exec(licence)?.[0];
  if (named) return named;
  const first = licence.split(/[;:(]|\. |, /)[0]!.trim();
  return first.length >= 4 ? first : licence;
}

/** What our records say in English where there is no licence to name: that none is stated, or that each data set has its own. */
export function unnamedLicence(licence: string): 'none' | 'perSet' | null {
  if (/^(?:none\b|not stated\b|no licence\b)/i.test(licence)) return 'none';
  return /^stated per data ?set\b/i.test(licence) ? 'perSet' : null;
}

/** The licence of a source in a few words, in the language of the page. */
export function licenceOf(t: TFunction, licence: string | null | undefined): string {
  const unnamed = licence ? unnamedLicence(licence) : 'none';
  if (unnamed) return t(unnamed === 'none' ? 'source.noLicence' : 'source.licencePerSet');
  return shortLicence(licence!);
}

/** Sources whose publisher does not check the readings: said beside the name wherever the data is shown. */
const UNVALIDATED = new Set(['pc_fvg', 'ehyd', 'styria_hydro']);

/**
 * Which series the notes are about; the helper reads the same file (src/soca_fm/chat/notes.py). ``before``: the note is only about
 * values before that day, and a series that began later does not carry it. ``sets``: sets inside a source that need a note of their
 * own, by the beginning of the keys of their series. ``without``: series the note is not about, by the beginning and the end of the
 * key: the count of what passed in the dark lacks nothing.
 */
const NOTE_BEFORE: Record<string, string> = rules.before;
const NOTE_OF_SET = rules.sets as [string, string][];
const WITHOUT_NOTE = rules.without as [string, string][];

/** Which note is about values of a source, or of the series with this key, from ``first`` on; null: none. As in notes.py. */
function noteCode(source: string, first?: string | null, seriesKey?: string): string | null {
  if (WITHOUT_NOTE.some(([start, end]) => seriesKey?.startsWith(start) && seriesKey.endsWith(end))) return null;
  const before = NOTE_BEFORE[source];
  if (before && first && Date.parse(first) >= Date.parse(before)) return null;
  return NOTE_OF_SET.find(([start]) => seriesKey?.startsWith(start))?.[1] ?? source;
}

/**
 * What a reader has to know before comparing the values of a source; nothing for most sources. ``first``: the first value of the one
 * series shown. ``seriesKey``: its key, for a set that differs from the rest of its source.
 */
export function SourceNote({ source, first, seriesKey }: { source: string; first?: string | null; seriesKey?: string }) {
  const { t } = useTranslation();
  const code = noteCode(source, first, seriesKey);
  const note = code && t(`sourceNote.${code}`, { defaultValue: '' });
  return note ? (
    <p className={css.note} role="note">
      {note}
    </p>
  ) : null;
}

/** The notes about the series of a place, each once; where several sources measure, each note says whose values it is about. */
export function PlaceNotes({ series, credits }: { series: Schemas['Series'][]; credits?: Credits }) {
  const { t } = useTranslation();
  const about = new Map<string, string>();
  for (const s of series) {
    const code = noteCode(s.source, s.first_ts, s.key);
    if (code) about.set(code, s.source);
  }
  // the same cameras, by the quarter and by the hour: one warning of the dark is enough
  if (about.has('telraam')) about.delete('nova_gorica_traffic');
  const several = new Set(series.map((s) => s.source)).size > 1;
  return [...about].map(([code, source]) => {
    const note = t(`sourceNote.${code}`, { defaultValue: '' });
    const credit = several && code === source && credits?.find((c) => c.source === source);
    return note ? (
      <p key={code} className={css.note} role="note">
        {credit && <b>{creditIn(t, credit)}: </b>}
        {note}
      </p>
    ) : null;
  });
}

export type Credits = Schemas['Credit'][];
/** A provider with several sources under one licence is named once. */
const once = (credits: Credits): Credits => [
  ...new Map(credits.map((c) => [`${creditOf(c)}|${shortLicence(c.licence ?? '')}`, c])).values(),
];
/** Tells the page whose data a part of it shows; null when the part has gone. */
type Tell = (part: string, credits: Credits | null) => void;
const Below = createContext<Tell | null>(null);

/** The parts of a dashboard do not name their sources one by one: all are named once, under them. */
export function CreditsBelow({ children }: { children: ReactNode }) {
  const [parts, setParts] = useState<Record<string, Credits>>({});
  const tell = useCallback<Tell>(
    (part, credits) =>
      setParts((before) => {
        const after = { ...before };
        if (credits) after[part] = credits;
        else delete after[part];
        return after;
      }),
    [],
  );
  const all = useMemo(() => {
    const by = new Map(Object.values(parts).flat().map((c) => [`${c.attribution ?? c.title}|${c.licence}`, c]));
    return [...by.values()].sort((a, b) => a.source.localeCompare(b.source));
  }, [parts]);
  return (
    <>
      <Below value={tell}>{children}</Below>
      <Named credits={all} />
    </>
  );
}

export function Attribution({ credits }: { credits: Credits | undefined }) {
  const tell = useContext(Below);
  const part = useId();
  const text = JSON.stringify(credits ?? []); // by what it says: many callers make a new list each time
  useEffect(() => {
    if (!tell) return;
    tell(part, JSON.parse(text) as Credits);
    return () => tell(part, null);
  }, [tell, part, text]);
  return tell ? null : <Named credits={credits} />;
}

function Named({ credits }: { credits: Credits | undefined }) {
  const { t } = useTranslation();
  if (!credits?.length) return null;
  return (
    <p className={css.attribution} data-credits>
      {t('attribution.label')}
      {': '}
      {once(credits).map((credit, i) => {
        const href = webAddress(credit.licence_url);
        const unnamed = credit.licence && unnamedLicence(credit.licence);
        const licence =
          credit.licence &&
          (unnamed ? t(`attribution.${unnamed}`) : t('attribution.licence', { licence: shortLicence(credit.licence) }));
        return (
          <span key={credit.source}>
            {i > 0 && '; '}
            {creditIn(t, credit)}
            {licence && ', '}
            {licence &&
              (href ? (
                <a href={href} title={credit.licence ?? undefined} rel="noreferrer noopener" target="_blank">
                  {licence}
                </a>
              ) : (
                <span title={credit.licence ?? undefined}>{licence}</span>
              ))}
            {UNVALIDATED.has(credit.source) && ` (${t('attribution.unvalidated')})`}
          </span>
        );
      })}
    </p>
  );
}
