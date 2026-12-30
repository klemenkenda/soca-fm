// The places of a card, the first at once and the others when asked for: a city has dozens of them.
import { Children, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import css from './org.module.css';

const MOST = 12;

/** `children`: the lines, the most important first. One or two more than there is room for are not hidden. */
export function Rows({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  const rows = Children.toArray(children);
  const fold = !all && rows.length > MOST + 2;
  return (
    <>
      <ul className={css.places}>{fold ? rows.slice(0, MOST) : rows}</ul>
      {fold && (
        <button type="button" className={css.older} onClick={() => setAll(true)}>
          {t('org.overview.showMore', { count: rows.length - MOST })}
        </button>
      )}
    </>
  );
}
