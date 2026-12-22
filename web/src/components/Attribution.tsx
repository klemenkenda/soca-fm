// Whoever the data is from is named wherever it is shown: the API sends the list with each answer.
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../api/client';
import css from './Attribution.module.css';

/** Only web addresses become links: the text comes from data. */
function webAddress(url: string | null | undefined): string | undefined {
  return url && /^https?:\/\//i.test(url) ? url : undefined;
}

type Credits = Schemas['Credit'][];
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
      {credits.map((credit, i) => {
        const href = webAddress(credit.licence_url);
        const licence = credit.licence && t('attribution.licence', { licence: credit.licence });
        return (
          <span key={credit.source}>
            {i > 0 && '; '}
            {credit.attribution ?? credit.title}
            {licence && ', '}
            {licence && (href ? <a href={href} rel="noreferrer noopener" target="_blank">{licence}</a> : licence)}
          </span>
        );
      })}
    </p>
  );
}
