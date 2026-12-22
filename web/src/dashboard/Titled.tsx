// The "i" of a widget: what its number means, in one paragraph. Fetched when it is opened, not before.
import { useId, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useIndicators } from '../api/queries';
import { Answer } from '../components/states';
import css from './dashboard.module.css';

export function Titled({ code, children }: { code?: string; children: ReactNode }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!code) return children;
  return (
    <>
      <div className={css.titled}>
        {children}
        <button
          type="button"
          className={css.info}
          aria-expanded={open}
          aria-controls={id}
          aria-label={t('dashboard.what')}
          title={t('dashboard.what')}
          onClick={() => setOpen(!open)}
        >
          i
        </button>
      </div>
      <div id={id} hidden={!open} className={css.definition}>
        {open && <Definition code={code} />}
      </div>
    </>
  );
}

function Definition({ code }: { code: string }) {
  const { t, i18n } = useTranslation();
  const list = useIndicators(i18n.language);
  return (
    <Answer query={list}>
      {(page) => {
        const about = page.items.find((i) => i.code === code);
        if (!about) return <p>{t('state.noData')}</p>;
        return (
          <>
            <p>{about.definition}</p>
            {about.basis_url && (
              <a href={about.basis_url} target="_blank" rel="noreferrer noopener">
                {t('dashboard.basis')}
              </a>
            )}
          </>
        );
      }}
    </Answer>
  );
}
