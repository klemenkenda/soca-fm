// What the assistant is, costs and is worth, in one line under the problems.
import { useTranslation } from 'react-i18next';

import type { Assist } from '../../api/assist';
import { formatNumber, formatTime } from '../../format';
import css from './assist.module.css';
import { money } from './money';

export function Strip({ assist }: { assist: Assist }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const { cost, judged, replay, why } = assist;
  const n = (v: number) => formatNumber(v, lang, 0);
  const limit = why === 'limit_day' || why === 'limit_month';
  const spent = (used: number, of: number) => (
    <dd>
      {t('assist.strip.of', { used: money(used, lang), limit: money(of, lang) })}
      <i aria-hidden="true"><b style={{ width: `${Math.min(100, of > 0 ? (100 * used) / of : 0)}%` }} data-full={used >= of || undefined} /></i>
    </dd>
  );
  return (
    <aside className={css.strip} aria-label={t('assist.strip.label')}>
      <p>
        <b>{t('assist.strip.name')}</b>{' '}
        <span className={css.state} data-ready={assist.ready || undefined}>{t(`assist.strip.${why ? (limit ? 'limit' : why) : 'ready'}`)}</span>
        {why && <span className={css.why}>{t(`assist.error.${why}`)}{limit && assist.opens_at && ` ${t('assist.opens', { time: formatTime(assist.opens_at, lang) })}`}</span>}
      </p>
      <dl>
        <div><dt>{t('assist.strip.today')}</dt>{spent(cost.day, cost.day_limit)}</div>
        <div><dt>{t('assist.strip.month')}</dt>{spent(cost.month, cost.month_limit)}</div>
        <div><dt>{t('assist.strip.judged')}</dt><dd>{judged.n > 0 ? t('assist.strip.judgedOf', { right: n(judged.right), n: n(judged.n) }) : t('assist.strip.judgedNone')}</dd></div>
        {replay && (
          <div>
            <dt>{t('assist.strip.replay')}</dt>
            <dd>{replay.enough ? t('assist.strip.replayOf', { right: n(replay.right), n: n(replay.n), rule: n(replay.simple_rule_right) }) : t('assist.strip.replayFew', { n: n(replay.n) })}</dd>
          </div>
        )}
        <div><dt>{t('assist.strip.cases')}</dt><dd>{n(assist.cases)}</dd></div>
      </dl>
    </aside>
  );
}
