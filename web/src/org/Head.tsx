// The heading of a page of a portal, with the switch that adds the neighbouring municipalities where the page takes them.
import { useContext, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ReachContext } from './context';
import css from './org.module.css';

export function Head({ title, reach, children }: { title: string; reach?: boolean; children?: ReactNode }) {
  const { t } = useTranslation();
  const switched = useContext(ReachContext);
  return (
    <header className={css.head}>
      {children}
      <h1>{title}</h1>
      {reach && switched && (
        <label className={css.reach}>
          <input type="checkbox" checked={switched.wide} onChange={(e) => switched.setWide(e.target.checked)} />
          {t('org.reach')}
        </label>
      )}
    </header>
  );
}
