// The picture on the card of a dashboard. It asks the API for nothing: a visitor has 60 requests a minute, and pages
// drawn small took more than half of them. Each of ours has a picture of its own in `cards`: its scene without the words
// (web/scripts/cards.mjs), or one motif painted by scripts/build_card_pictures.py. One that somebody makes gets the
// picture of its field.
import { useTranslation } from 'react-i18next';

import css from './gallery.module.css';
import { motifOf } from './motif';

const pictures = import.meta.glob<string>('./cards/*.webp', { eager: true, query: '?url', import: 'default' });

/** What these show is invented, as the real values are not for everybody or change all the time: the picture says so. */
const INVENTED = new Set(['_board', '_situation', 'buoy-vida', 'daily-situation', 'power-grid']);

export function Picture({ slug, quantities = [], category }: { slug: string; quantities?: readonly string[]; category?: string | null }) {
  const { t } = useTranslation();
  const own = pictures[`./cards/${slug}.webp`];
  return (
    <div className={css.picture} aria-hidden="true">
      <img src={own ?? pictures[`./cards/${motifOf(quantities, category)}.webp`]} alt="" width={640} height={400} loading="lazy" decoding="async" />
      {INVENTED.has(slug) && <span className={css.example}>{t('dashboard.example')}</span>}
    </div>
  );
}
