// What the icons mean, in words: the shape, the fill, the symbol.
import { Fragment } from 'react';
import { useTranslation } from 'react-i18next';

import { AlertIcon } from './AlertIcon';
import css from './AlertKey.module.css';
import { HAZARDS, MISSING, WRONG } from './kinds';

/** `all`: also the alerts on sensors and on the system, which only operators see. */
export function AlertKey({ all }: { all: boolean }) {
  const { t } = useTranslation();
  return (
    <details className={css.key}>
      <summary>{t('alertKey.title')}</summary>
      <dl>
        <dt>{t('alertKey.level')}</dt>
        <dd>
          {(['warning', 'alarm'] as const).map((level) => (
            <span key={level}>
              <AlertIcon shape="hazard" glyph="other" level={level} size={22} /> {t(`chart.level.${level}`)}
            </span>
          ))}
          <span>
            <AlertIcon shape="hazard" glyph="other" level="warning" size={22} expected /> {t('expected.short')}
          </span>
        </dd>
        {all && (
          <>
            <dt>{t('alertKey.shape')}</dt>
            <dd>
              <span>
                <AlertIcon shape="hazard" glyph="water" level="warning" size={22} /> {t('alertKey.hazard')}
              </span>
              <span>
                <AlertIcon shape="sensor" glyph="silent" level="warning" size={22} /> {t('alertKey.sensor')}
              </span>
              <span>
                <AlertIcon shape="source" glyph="system" level="warning" size={22} /> {t('alertKey.source')}
              </span>
            </dd>
          </>
        )}
        <dt>{t('alertKey.hazards')}</dt>
        <dd>
          {HAZARDS.map((g) => (
            <span key={g}>
              <AlertIcon shape="hazard" glyph={g} level="warning" size={22} /> {t(`alertKind.${g}`)}
            </span>
          ))}
        </dd>
        {all &&
          ([['values', WRONG], ['data', MISSING]] as const).map(([kind, glyphs]) => (
          <Fragment key={kind}>
            <dt>{t(`alertKey.${kind}`)}</dt>
            <dd>
              {glyphs.map((g) => (
                <span key={g}>
                  <AlertIcon shape="sensor" glyph={g} level="warning" size={22} /> {t(`alertKind.${g}`)}
                </span>
              ))}
            </dd>
          </Fragment>
          ))}
      </dl>
    </details>
  );
}
