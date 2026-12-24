// The helper beside the page (D-205): a question in words, an answer in words and in blocks that we draw. A language
// model answers and can be wrong; that is said all the time.
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { formatTime } from '../../format';
import i18n from '../../i18n';
import en from '../../i18n/locales/chat/en.json';
import sl from '../../i18n/locales/chat/sl.json';
import page from '../../pages/page.module.css';
import { Icon } from '../../shell/icons';
import { BlockView } from './Blocks';
import css from './chat.module.css';
import type { ChatState, Turn } from './types';
import { useConversation, useSent } from './useConversation';

for (const [lang, words] of [['en', en], ['sl', sl]] as const) i18n.addResourceBundle(lang, 'translation', { chat: words }, true, false);

const EXAMPLES = ['find', 'show', 'analyse', 'follow'] as const;

export default function Chat({ state, onClose }: { state: ChatState; onClose: () => void }) {
  const { t, i18n: { language: lang } } = useTranslation();
  const { turns, ask, refused, clear } = useConversation();
  const [text, setText] = useState('');
  const field = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLLIElement>(null);
  const last = turns.at(-1);
  const busy = last?.state === 'queued' || last?.state === 'working';
  useEffect(() => field.current?.focus(), []);
  // the newest question comes to the top of the list, and its answer grows below it; the page itself does not move
  useEffect(() => {
    const [list, item] = [end.current?.parentElement, end.current];
    if (list && item) list.scrollTop = item.offsetTop - list.offsetTop - 16;
  }, [last?.id]);
  const put = (question: string) => {
    if (question.trim().length < 2 || busy || !state.ready) return;
    ask(question.trim(), { onSuccess: () => setText('') });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    put(text);
  };
  return (
    <aside className={css.panel} aria-label={t('chat.title')} onKeyDown={(e) => e.key === 'Escape' && onClose()}>
      <header>
        <h2>{t('chat.title')}</h2>
        {turns.length > 0 && <button type="button" className={page.pick} onClick={clear}>{t('chat.clear')}</button>}
        <button type="button" className={css.close} aria-label={t('chat.close')} onClick={onClose}>×</button>
      </header>
      <ol className={css.turns} aria-live="polite">
        {turns.length === 0 && (
          <li className={css.empty}>
            <p>{t('chat.hello')}</p>
            {state.ready && <Suggested title={t('chat.try')} items={EXAMPLES.map((k) => t(`chat.examples.${k}`))} onPick={put} />}
          </li>
        )}
        {turns.map((turn, i) => (
          <li key={turn.id} ref={i === turns.length - 1 ? end : undefined}>
            <p className={css.question}><span>{t('chat.you')}</span>{turn.question}</p>
            <Reply turn={turn} />
            {turn === last && turn.state === 'done' && turn.suggestions.length > 0 && state.ready && <Suggested title={t('chat.next')} items={turn.suggestions} onPick={put} />}
            {turn === last && turn.state === 'failed' && turn.error !== 'withheld' && state.ready && <button type="button" className={page.button} onClick={() => put(turn.question)}>{t('chat.again')}</button>}
          </li>
        ))}
      </ol>
      <form onSubmit={submit}>
        {refused && state.ready && <p className={css.failed} role="alert">{t('chat.refusedAsk')}</p>}
        {state.ready ? (
          <div className={css.field}>
            <textarea
              ref={field} rows={2} maxLength={500} value={text} aria-label={t('chat.ask')} placeholder={t('chat.ask')}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
                e.preventDefault();
                put(text);
              }}
            />
            <button type="submit" aria-label={t('chat.send')} title={t('chat.send')} disabled={busy || !text.trim()}><Icon name="send" size={18} /></button>
          </div>
        ) : (
          <p className={css.closed}>{state.why && state.why !== 'off' && state.why !== 'no_key' && state.opens_at ? t(`chat.limit.${state.why}`, { time: formatTime(state.opens_at, lang) }) : t('chat.off')}</p>
        )}
        <small>{state.model && `${t('chat.model', { name: state.model_name ?? state.model, id: state.model, provider: state.provider, interpolation: { escapeValue: false } })} `}{t('chat.always')}{state.ready && ` ${t('chat.left', { n: state.left_today })}.`}</small>
      </form>
    </aside>
  );
}

/** The server gives up by itself after about 75 s; past this nobody may be there to answer. */
const LONG_MS = 90_000;

function Reply({ turn }: { turn: Turn }) {
  const { t } = useTranslation();
  const [late, setLate] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setLate(true), LONG_MS);
    return () => window.clearTimeout(timer);
  }, []);
  if (turn.state === 'queued' || turn.state === 'working')
    return (
      <div className={css.working}>
        <p><i aria-hidden="true" />{turn.step ? t(`chat.step.${turn.step}`) : t('chat.waits')}</p>
        <small>{t(late ? 'chat.late' : 'chat.takes')}</small>
      </div>
    );
  if (turn.state === 'failed') return <p className={css.failed}>{t(turn.error === 'withheld' ? 'chat.error.withheld' : turn.error === 'timeout' ? 'chat.error.timeout' : turn.error === 'day' || turn.error === 'month' ? 'chat.error.limit' : 'chat.failed')}</p>;
  return (
    <div className={css.reply} data-outcome={turn.outcome} lang={turn.lang}>
      <p className={css.words}>{turn.text ?? t('chat.nothing')}</p>
      {turn.written_by === 'server' && (turn.why === 'hidden' || turn.why === 'numbers') && <p className={css.server}>{t(`chat.server.${turn.why}`)}</p>}
      {turn.written_by === 'model' && turn.why === 'hidden' && <p className={css.server}>{t('chat.server.filled')}</p>}
      {turn.blocks.map((b, i) => <BlockView key={i} block={b} />)}
      <Sent id={turn.id} />
    </div>
  );
}

/** What left our server for this answer, word for word; asked for only when somebody opens it. */
function Sent({ id }: { id: number }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const sent = useSent(id, open);
  return (
    <details className={css.sent} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>{t('chat.sent')}</summary>
      {sent.data && <pre tabIndex={0}>{sent.data.text ?? t('chat.sentNothing')}</pre>}
      {sent.isError && <p>{t('states.error')}</p>}
    </details>
  );
}

function Suggested({ title, items, onPick }: { title: string; items: string[]; onPick: (q: string) => void }) {
  return (
    <div className={css.suggested}>
      <small>{title}</small>
      {items.map((q) => <button key={q} type="button" onClick={() => onPick(q)}>{q}</button>)}
    </div>
  );
}
