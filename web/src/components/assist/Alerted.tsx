// The assistant in an opened line of the alerts page (D-203): one question for all alerts of the line. Never for
// hazards. Who may not use it, and everybody while it is switched off, sees nothing new here.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useAssess, useAssessments, useAssist } from '../../api/assist';
import { formatTime } from '../../format';
import page from '../../pages/page.module.css';
import css from './assist.module.css';
import { answerOf, MOST_ALERTS } from './line';
import { Panel } from './Panel';
import { whyRefused, type Refusal } from './refusal';
import './words';

/** `ids`: the open alerts of the line, the leading one first. */
export default function Alerted({ ids }: { ids: number[] }) {
  const { t, i18n } = useTranslation();
  const assist = useAssist().data;
  const list = useAssessments(!!assist);
  const assess = useAssess();
  const [failed, setFailed] = useState<Refusal | null>(null);
  if (!assist || !list.data) return null;
  const a = answerOf(ids, list.data.items);
  const limit = assist.why === 'limit_day' || assist.why === 'limit_month' ? assist.why : null;
  if (!a && !assist.ready && !limit) return null;
  const ask = () => {
    setFailed(null);
    assess.mutate({ about: 'alert', alert_ids: ids.slice(0, MOST_ALERTS) }, { onError: (e) => setFailed(whyRefused(e)) });
  };
  return (
    <div className={css.alerted}>
      {!a && <button type="button" className={page.button} disabled={!assist.ready || assess.isPending} onClick={ask}>{t('assist.assess')}</button>}
      <small>{t('assist.noPlaces')}</small>
      {!a && limit && <small>{t(`assist.error.${limit}`)}{assist.opens_at && ` ${t('assist.opens', { time: formatTime(assist.opens_at, i18n.language) })}`}</small>}
      {failed && <p className={css.failed} role="alert">{t(`assist.${failed}`)}</p>}
      {a && <Panel key={a.id} a={a} onAgain={assist.ready ? ask : undefined} />}
    </div>
  );
}
