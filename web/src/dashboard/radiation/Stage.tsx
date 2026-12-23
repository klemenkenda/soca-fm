// The landscape with the words on its left and the instrument on its right; on a telephone they stand below it.
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useWidth } from '../buoy/parts';
import { useStill } from '../through/still';
import type { Usual } from './data';
import { Gauge } from './Gauge';
import type { Air } from './air';
import { Place } from './Place';
import css from './radiation.module.css';

export function Stage({ air, value, usual, guess, sub, playing, falling, children }: {
  air: Air;
  value: number | null;
  usual: Usual;
  guess?: number | null;
  sub?: string;
  playing: boolean;
  falling?: 'rain' | 'snow';
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const { ref, width } = useWidth();
  const still = useStill();
  const narrow = width > 0 && width < 760;
  const height = narrow ? Math.round(width * 0.72) : Math.min(520, Math.round(width * 0.44));
  return (
    <div ref={ref}>
      {width > 0 && (
        <div className={css.stage} data-narrow={narrow || undefined}>
          <div className={css.picture} style={{ height }}>
            <Place air={air} still={still} width={width} height={height} falling={falling} />
          </div>
          <ul className={css.legend}>
            {(['air', 'washed', 'ground'] as const).map((k) => (
              <li key={k} data-kind={k}>
                {t(`radiation.legend.${k}`)}
              </li>
            ))}
            <li>{t('radiation.drawn')}</li>
            <li>
              <a href="https://commons.wikimedia.org/wiki/File:Rate%C4%8De_-_field.jpg">{t('radiation.photo')}</a>{'; '}
              <a href="https://creativecommons.org/licenses/by-sa/3.0/">{t('radiation.photoLicence')}</a>
            </li>
          </ul>
          <div className={css.over}>
            <section className={css.card} aria-live={playing ? 'off' : 'polite'}>
              {children}
            </section>
            <section className={css.card}>
              <Gauge value={value} usual={usual} guess={guess} sub={sub} />
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
