// One assessment: what happened, why and how sure, how urgent, what next, on what it rests; then the reader's judgement
// and what was sent. All words of the model are plain text; links are made here, from ids.
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { underWay, useJudge, useSent, type Assessment, type AssistAnswer, type AssistCase } from '../../api/assist';
import { formatDuration, formatLocalDay, formatNumber, formatTime } from '../../format';
import page from '../../pages/page.module.css';
import { Copied } from '../account/parts';
import { Answer } from '../states';
import css from './assist.module.css';
import { money } from './money';

const PULLS = 'https://github.com/klemenkenda/soca-fm/pull/';

export function Panel({ a, onAgain }: { a: Assessment; onAgain?: () => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const again = onAgain && !underWay(a) && (a.state === 'failed' || a.outdated || a.verdict?.verdict === 'wrong');
  return (
    <div className={css.panel} role="region" aria-label={t('assist.panel')}>
      <div aria-live="polite">
        {underWay(a) && <p className={css.thinking}><i aria-hidden="true" />{t(`assist.${a.state as 'queued' | 'thinking'}`)}</p>}
        {a.state === 'failed' && <p className={css.failed}>{t(`assist.error.${a.error ?? 'failed'}`)}</p>}
        {a.over ? <p className={css.mark}>{t('assist.over')}</p> : a.outdated && <p className={css.mark}>{t('assist.outdated')}</p>}
      </div>
      {again && <button type="button" className={page.button} onClick={onAgain}>{t('assist.again')}</button>}
      {a.answer && (
        <>
          <p className={css.machine}>{t('assist.machine')}</p>
          <Said a={a} answer={a.answer} />
          <Judge a={a} />
        </>
      )}
      {!underWay(a) && (
        <footer className={css.foot}>
          {a.made_at && a.model && <span>{t('assist.made', { time: formatTime(a.made_at, lang), model: a.model })}</span>}
          <Sent id={a.id} />
        </footer>
      )}
    </div>
  );
}

function Said({ a, answer }: { a: Assessment; answer: AssistAnswer }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const own = lang === 'en' ? 'en' : 'sl';
  const past = a.past;
  const n = (v: number) => formatNumber(v, lang, 0);
  return (
    <dl className={css.said}>
      <dt>{t('assist.what')}</dt>
      <dd>{answer.what[own]}</dd>
      <dt>{t('assist.cause')}</dt>
      <dd>
        {answer.cause ? answer.cause[own] : t('assist.causeUnknown')}{' '}
        {answer.cause && <span className={css.sure} data-sure={answer.sure}>{t(`assist.sure.${answer.sure}`)}</span>}
      </dd>
      <dt>{t('assist.urgent')}</dt>
      <dd>
        <span className={css.urgency} data-urgency={answer.urgency}>{t(`assist.urgency.${answer.urgency}`)}</span>{' '}
        {answer.passes !== 'unknown' && t(`assist.passes.${answer.passes}`)}
      </dd>
      <dt>{t('assist.next')}</dt>
      <dd>
        {answer.next[own]}
        {answer.command && <div className={css.command}><small>{t('assist.command')}</small><Copied value={answer.command.text} label={t('assist.command')} /></div>}
      </dd>
      {a.about !== 'problem' && a.covers.length > 0 && (
        <>
          <dt>{t('assist.covers')}</dt>
          <dd><ul className={css.cases}>{a.covers.map((c) => <li key={`${c.machine} ${c.key}`}><Title of={c} /></li>)}</ul></dd>
        </>
      )}
      {a.about !== 'state' && (
        <>
          <dt>{t('assist.before')}</dt>
          <dd>
            {past && past.n > 0 ? t(`assist.past.${past.of as 'same_kind_and_job' | 'same_kind_and_source'}`, { n: n(past.n), over: n(past.over_within_6h) }) : t('assist.past.none')}
            {past?.median_min != null && past.n > 0 && ` ${past.median_min < 1 ? t('assist.past.brief') : t('assist.past.median', { time: formatDuration(past.median_min * 60, lang) })}`}
            {past?.this_one_lasts_longer && ` ${t('assist.past.longer')}`}
          </dd>
        </>
      )}
      <dt>{t('assist.cases')}</dt>
      <dd>{answer.cases.length === 0 ? t('assist.noCases') : <ul className={css.cases}>{answer.cases.map((c) => <Case key={c.id} c={c} />)}</ul>}</dd>
    </dl>
  );
}

/** What it is called: rules have a name in both languages, our own records and lessons only in English. */
function Title({ of }: { of: { title: string; title_sl?: string | null } }) {
  const own = useTranslation().i18n.language !== 'en' && of.title_sl;
  return own ? <span>{own}</span> : <span lang="en">{of.title}</span>;
}

function Case({ c }: { c: AssistCase }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const lesson = c.origin === 'lesson';
  const pull = c.decision?.match(/^#(\d+)$/)?.[1];
  // a lesson is in English; what a reader wrote may be in either language
  return (
    <li>
      {c.assessment_id != null ? <Link to={`/ops/machines?assessment=${c.assessment_id}`}><Title of={c} /></Link> : <Title of={c} />}
      <small>
        {[
          formatLocalDay(c.date, lang),
          lesson ? t('assist.case.lesson') : c.lasted_s != null ? c.lasted_s < 60 ? t('assist.case.brief') : t('assist.case.lasted', { time: formatDuration(c.lasted_s, lang) }) : t('assist.case.stillOpen'),
          // the record of a problem does not say why it ended; only a lesson knows
          lesson && c.ended !== 'unknown' && t(`assist.case.${c.ended}`),
        ].filter(Boolean).join(', ')}
        {c.decision && <>{', '}{pull ? <a href={PULLS + pull} target="_blank" rel="noreferrer">{c.decision}</a> : c.decision}</>}
      </small>
      {c.really && <span className={css.really}>{t('assist.case.really', { text: '' })}<span lang={lesson ? 'en' : undefined}>{c.really}</span></span>}
    </li>
  );
}

/** Right or wrong, and what it really was. It can be changed later. */
function Judge({ a }: { a: Assessment }) {
  const { t, i18n } = useTranslation();
  const judge = useJudge(a.id);
  const [writing, setWriting] = useState(false);
  const [changing, setChanging] = useState(false);
  const [really, setReally] = useState(a.verdict?.really ?? '');
  const done = () => { setWriting(false); setChanging(false); };
  const save = (e: FormEvent) => {
    e.preventDefault();
    judge.mutate({ verdict: 'wrong', really: really.trim() }, { onSuccess: done });
  };
  const v = a.verdict;
  return (
    <div className={css.judge}>
      {v && !changing ? (
        <p>
          <b data-verdict={v.verdict}>{t(v.verdict === 'right' ? 'assist.judge.saidRight' : 'assist.judge.saidWrong')}</b>
          {v.really && <> {t('assist.case.really', { text: v.really })}</>}{' '}
          <small>{v.by ? t('assist.judge.by', { who: v.by, time: formatTime(v.at, i18n.language) }) : formatTime(v.at, i18n.language)}</small>{' '}
          <button type="button" className={page.pick} onClick={() => setChanging(true)}>{t('assist.judge.change')}</button>
        </p>
      ) : (
        <p>
          <span>{t('assist.judge.ask')}</span>
          <button type="button" className={page.button} disabled={judge.isPending} onClick={() => judge.mutate({ verdict: 'right', really: '' }, { onSuccess: done })}>{t('assist.judge.right')}</button>
          <button type="button" className={page.button} aria-expanded={writing} disabled={judge.isPending} onClick={() => setWriting(true)}>{t('assist.judge.wrong')}</button>
        </p>
      )}
      {writing && (
        <form onSubmit={save}>
          <label htmlFor={`really-${a.id}`}>{t('assist.judge.really')}</label>
          <input id={`really-${a.id}`} value={really} maxLength={300} aria-describedby={`hint-${a.id}`} onChange={(e) => setReally(e.target.value)} autoFocus />
          <button type="submit" className={page.button} disabled={judge.isPending}>{t('assist.judge.save')}</button>
          <button type="button" className={page.button} onClick={done}>{t('assist.judge.cancel')}</button>
          <small id={`hint-${a.id}`}>{t('assist.judge.hint')}</small>
        </form>
      )}
      {judge.isError && <p className={css.failed} role="alert">{t('assist.judge.failed')}</p>}
    </div>
  );
}

function Sent({ id }: { id: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [open, setOpen] = useState(false);
  const sent = useSent(id, open);
  const n = (v: number) => formatNumber(v, lang, 0);
  return (
    <>
      <button type="button" className={page.pick} aria-expanded={open} onClick={() => setOpen(!open)}>{t('assist.sent.show')}</button>
      {open && (
        <div className={css.sent}>
          <Answer query={sent}>
            {(s) => (
              <>
                <p>{t(s.text == null ? 'assist.sent.nothing' : 'assist.sent.lead')}</p>
                {s.text != null && <pre className={page.log} tabIndex={0} lang="en">{s.text}</pre>}
                <p>
                  {[
                    s.tokens_in != null && s.tokens_out != null && t('assist.sent.tokens', { in: n(s.tokens_in), out: n(s.tokens_out) }),
                    t('assist.sent.cost', { cost: money(s.cost, lang) }),
                    s.taken_out.length > 0 && t('assist.sent.removed', { list: s.taken_out.map((k) => `${t(`assist.sent.kind.${k.kind as 'path'}`, { defaultValue: k.kind })} ${n(k.n)}`).join(', ') }),
                  ].filter(Boolean).join(' · ')}
                </p>
              </>
            )}
          </Answer>
        </div>
      )}
    </>
  );
}
