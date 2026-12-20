// Whoever the data is from is named wherever it is shown: the API sends the list with each answer.
import { useTranslation } from 'react-i18next';

import type { Schemas } from '../api/client';
import css from './Attribution.module.css';

/** Only web addresses become links: the text comes from data. */
function webAddress(url: string | null | undefined): string | undefined {
  return url && /^https?:\/\//i.test(url) ? url : undefined;
}

export function Attribution({ credits }: { credits: Schemas['Credit'][] | undefined }) {
  const { t } = useTranslation();
  if (!credits?.length) return null;
  return (
    <p className={css.attribution}>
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
