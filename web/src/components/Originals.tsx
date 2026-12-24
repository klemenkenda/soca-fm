import { useTranslation } from 'react-i18next';

import type { components } from '../api/schema';
import { formatDay } from '../format';

const web = (url: string) => (/^https?:\/\//i.test(url) ? url : undefined);

type Original = components['schemas']['Original'];

/** The publisher's own files that the values are read from, with the day we got them. */
export function Originals({ files }: { files: Original[] }) {
  const { t, i18n } = useTranslation();
  return (
    <>
      {files.map((f) => (
        <span key={f.name}>
          <a href={web(f.url)} target="_blank" rel="noreferrer noopener">
            {f.name}
          </a>{' '}
        </span>
      ))}
      <br />
      {t('source.originalsNote', { day: formatDay(files.map((f) => f.fetched).sort().at(-1)!, i18n.language) })}
    </>
  );
}
