// A download that asks first: the licences of the sources the file holds, and the promise to keep
// them, before the file is fetched. Every time: one file may hold data of other sources than the last.
import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useSources } from '../api/queries';
import css from './Download.module.css';

/** Only addresses of the web are links (a source's own text could hold anything). */
const webUrl = (url: string | null | undefined) => (url && /^https?:\/\//i.test(url) ? url : undefined);

export function Download({
  href,
  sources,
  className,
  children,
}: {
  href: string;
  /** names of the sources whose data the file holds */
  sources: string[];
  className?: string;
  children: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <>
      <a
        className={className}
        href={href}
        onClick={(event) => {
          event.preventDefault(); // the file comes from the dialog, once the licences are agreed to
          setOpen(true);
        }}
        aria-haspopup="dialog"
      >
        {children}
      </a>
      {open && <Licences href={href} names={sources} lang={i18n.language} onClose={() => setOpen(false)} t={t} />}
    </>
  );
}

function Licences({
  href,
  names,
  lang,
  onClose,
  t,
}: {
  href: string;
  names: string[];
  lang: string;
  onClose: () => void;
  t: ReturnType<typeof useTranslation>['t'];
}) {
  const sources = useSources(lang);
  const [agreed, setAgreed] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const title = useId();
  const unique = [...new Set(names)];
  const known = new Map((sources.data?.items ?? []).map((s) => [s.name, s]));

  // the dialog holds the focus while open; Escape and a click beside it close it
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.querySelector<HTMLElement>('input, a, button')?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
      if (e.key !== 'Tab' || !box.current) return;
      const all = [...box.current.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input')];
      const first = all[0];
      const last = all.at(-1);
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last?.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first?.focus();
      }
    };
    window.addEventListener('keydown', key);
    return () => {
      window.removeEventListener('keydown', key);
      before?.focus();
    };
  }, [onClose]);

  return (
    <div className={css.backdrop} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={box} className={css.dialog} role="dialog" aria-modal="true" aria-labelledby={title}>
        <h2 id={title}>{t('licence.title')}</h2>
        <p className={css.lead}>{t('licence.lead', { count: unique.length })}</p>
        <ul className={css.sources}>
          {unique.map((name) => {
            const s = known.get(name);
            const url = webUrl(s?.licence_url);
            return (
              <li key={name}>
                <b>{s?.title ?? name}</b>
                <span>
                  {url ? (
                    <a href={url} target="_blank" rel="noreferrer noopener">
                      {s?.licence ?? t('licence.text')}
                    </a>
                  ) : (
                    (s?.licence ?? t('source.noLicence'))
                  )}
                </span>
                {s?.attribution && <span className={css.cite}>{t('licence.cite', { text: s.attribution })}</span>}
              </li>
            );
          })}
        </ul>
        <label className={css.agree}>
          <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />
          {t('licence.agree')}
        </label>
        <div className={css.buttons}>
          <button type="button" className={css.cancel} onClick={onClose}>
            {t('licence.cancel')}
          </button>
          {agreed ? (
            <a className={css.go} href={href} download onClick={() => window.setTimeout(onClose, 0)}>
              {t('licence.download')}
            </a>
          ) : (
            <button type="button" className={css.go} disabled>
              {t('licence.download')}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
