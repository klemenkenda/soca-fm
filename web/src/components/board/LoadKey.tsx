import { useTranslation } from 'react-i18next';

import { formatNumber } from '../../format';
import css from './board.module.css';
import { STEPS, type Load } from './load';

/** What the colours of the municipalities mean, and the numbers of the one that was chosen. Nothing on a quiet day. */
export function LoadKey({ loads, chosen }: { loads: Map<number, Load>; chosen: Load | null }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const coloured = [...loads.values()].filter((l) => l.step > 0).sort((a, b) => b.rate! - a.rate!);
  // no intervention in the whole country in 24 hours does not happen: this reader may not see them, and 0 would be untrue
  if (loads.size === 0 || (coloured.length === 0 && !chosen)) return null;
  const say = (l: Load) =>
    `${l.name}: ${t('board.load.count', { count: l.n, n: formatNumber(l.n, lang) })}${
      l.rate === null ? '' : `, ${t('board.load.rate', { rate: formatNumber(l.rate, lang, l.rate < 10 ? 1 : 0) })}`
    }`;
  return (
    <div className={css.key}>
      {chosen && <b role="status">{say(chosen)}</b>}
      <span>{t('board.load.title')}</span>
      <span className={css.steps} aria-hidden="true">
        {STEPS.map((s, i) => (
          <span key={s} data-load={i + 1}>
            {formatNumber(s, lang, 1)}
            {i === STEPS.length - 1 && '+'}
          </span>
        ))}
      </span>
      <ul className={css.hidden}>
        {coloured.map((l) => (
          <li key={l.id}>{say(l)}</li>
        ))}
      </ul>
    </div>
  );
}
