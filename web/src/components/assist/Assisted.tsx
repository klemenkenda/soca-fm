// The open problems with the assistant beside them (D-203): a button at each, one for the whole state, the answer under
// its problem, and what the assistant costs. Who may not use it sees the list alone.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { ApiError } from '../../api/client';
import { underWay, useAssess, useAssessment, useAssessments, useAssist, type Asked, type Assessment, type Assist } from '../../api/assist';
import { formatTime } from '../../format';
import i18n from '../../i18n';
import en from '../../i18n/locales/assist/en.json';
import sl from '../../i18n/locales/assist/sl.json';
import page from '../../pages/page.module.css';
import { ProblemList, type OpenProblem } from '../ops/Problems';
import { Answer } from '../states';
import css from './assist.module.css';
import { Panel } from './Panel';
import { Strip } from './Strip';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { assist: words }, true, false);

const MACHINES = ['sentinel', 'atena'] as const;
const WHOLE = 'state';
/** Answers to a question that asking again does not change. */
const REFUSED: Partial<Record<number, 'nothingMayLeave' | 'notOpen'>> = { 404: 'notOpen', 409: 'nothingMayLeave' };
/** What the assistant is asked about a problem; null: it cannot be named to it. */
function askOf(p: OpenProblem): Asked | null {
  const machine = MACHINES.find((m) => m === p.role);
  return machine && p.key ? { about: 'problem', machine, key: p.key } : null;
}
const idOf = (a: Pick<Assessment, 'about' | 'machine' | 'key'>) => (a.about === 'state' ? WHOLE : `${a.machine} ${a.key}`);

export default function Assisted({ items, whole }: { items: OpenProblem[]; whole: boolean }) {
  const assist = useAssist();
  return assist.data ? <With assist={assist.data} items={items} whole={whole} /> : <ProblemList items={items} />;
}

function With({ assist, items, whole }: { assist: Assist; items: OpenProblem[]; whole: boolean }) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const stored = Number(params.get('assessment')) || null;
  const list = useAssessments(true);
  const [open, setOpen] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ id: string; why: 'notSent' | 'nothingMayLeave' | 'notOpen' } | null>(null);
  const assess = useAssess();
  const there = new Map((list.data?.items ?? []).map((a) => [idOf(a), a]));

  const ask = (body: Asked) => {
    const id = idOf(body);
    setOpen(id);
    setFailed(null);
    assess.mutate(body, { onError: (e) => setFailed({ id, why: (e instanceof ApiError && REFUSED[e.status]) || 'notSent' }) });
  };
  // switched off or not set up: no buttons to start with, the line below says why. At a limit they stay, closed.
  const canStart = assist.ready || assist.why === 'limit_day' || assist.why === 'limit_month';

  const side = (body: Asked | null, title: string, label: string) => {
    if (!body) return null;
    const id = idOf(body);
    const a = there.get(id);
    const isOpen = open === id;
    if (a)
      return (
        <div className={css.side}>
          {a.state === 'done' && a.answer && <span className={css.urgency} data-urgency={a.answer.urgency}>{t(`assist.urgency.${a.answer.urgency}`)}</span>}
          {underWay(a) && <span className={css.wait}>{t('assist.wait')}</span>}
          <button type="button" className={page.button} aria-expanded={isOpen} aria-label={`${t(isOpen ? 'assist.hide' : 'assist.show')}: ${title}`} onClick={() => setOpen(isOpen ? null : id)}>
            {t(isOpen ? 'assist.hide' : 'assist.show')}
          </button>
        </div>
      );
    if (!canStart) return null;
    return (
      <div className={css.side}>
        <button type="button" className={page.button} disabled={!assist.ready || assess.isPending} aria-label={t('assist.assessNamed', { title })} onClick={() => ask(body)}>
          {label}
        </button>
      </div>
    );
  };
  const below = (body: Asked | null) => {
    if (!body) return null;
    const id = idOf(body);
    const a = there.get(id);
    return (
      <>
        {failed?.id === id && <p className={css.failed} role="alert">{t(`assist.${failed.why}`)}</p>}
        {a && open === id && <Panel key={a.id} a={a} onAgain={assist.ready ? () => ask(body) : undefined} />}
      </>
    );
  };

  const all: Asked = { about: 'state' };
  return (
    <>
      {stored && <Stored id={stored} onClose={() => setParams((p) => { p.delete('assessment'); return p; }, { replace: true })} />}
      {whole && items.length > 0 && (
        <div className={css.whole} data-there={there.has(WHOLE) || undefined}>
          <div className={css.wholeHead}>
            {there.has(WHOLE) && <b>{t('assist.whole')}</b>}
            {side(all, t('assist.whole'), t('assist.assessAll'))}
          </div>
          {below(all)}
        </div>
      )}
      <ProblemList items={items} side={(p) => side(askOf(p), p.title ?? '', t('assist.assess'))} below={(p) => below(askOf(p))} />
      <Strip assist={assist} />
    </>
  );
}

/** An assessment that a similar case points to; its problem may be long over. */
function Stored({ id, onClose }: { id: number; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const query = useAssessment(id);
  const title = (a: Assessment) => (a.about === 'state' ? t('assist.whole') : (a.covers[0]?.title ?? a.key));
  return (
    <section className={css.stored} aria-label={t('assist.older')}>
      <button type="button" className={page.button} onClick={onClose}>{t('assist.close')}</button>
      <Answer query={query}>
        {(a) => (
          <>
            <b>{title(a)}</b>
            {a.since && <small>{formatTime(a.since, i18n.language)}</small>}
            <Panel a={a} />
          </>
        )}
      </Answer>
    </section>
  );
}
