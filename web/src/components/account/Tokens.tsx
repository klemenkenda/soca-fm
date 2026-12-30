// The caller's API tokens: with one, an assistant such as Claude Code or a script reads the data in the person's name.
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { Link } from '../Link';
import { useCreateToken, useRevokeToken, useTokens, type Token, type User } from '../../api/accounts';
import { ApiError } from '../../api/client';
import { codePath } from '../../auth';
import { formatDay, formatTime } from '../../format';
import page from '../../pages/page.module.css';
import { Answer } from '../states';
import css from './account.module.css';
import { Copied, Note, Sure } from './parts';

const DAYS = [30, 90, 180, 365];
const DAY_MS = 86_400_000;
const ANCHOR = 'tokens'; // /account#tokens
const OPERATORS = ['operator', 'admin'];

/** The line that adds this site to Claude Code. */
const claudeLine = (token: string) =>
  `claude mcp add --transport http soca-dt ${window.location.origin}/mcp --header "Authorization: Bearer ${token}"`;

function Failed({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  const status = error instanceof ApiError ? error.status : 0;
  if (status !== 403) return <Note level="bad">{t('tokens.failed.other')}</Note>;
  return (
    <Note level="bad">
      {t('tokens.failed.403')} <Link to={codePath(`/account#${ANCHOR}`)}>{t('secondFactor.action')}</Link>
    </Note>
  );
}

function Made({ token, onDone }: { token: string; onDone: () => void }) {
  const { t } = useTranslation();
  return (
    <div className={`${css.panel} ${css.made}`} role="status">
      <h3>{t('tokens.made')}</h3>
      <p>{t('tokens.once')}</p>
      <Copied value={token} label={t('tokens.token')} />
      <p>{t('tokens.claude')}</p>
      <Copied value={claudeLine(token)} label={t('tokens.line')} />
      <p className={css.byHand}>{t('tokens.plain')}</p>
      <button type="button" className={page.button} onClick={onDone}>
        {t('tokens.done')}
      </button>
    </div>
  );
}

function NewToken({ me, onMade, onCancel }: { me: User; onMade: (token: string) => void; onCancel: () => void }) {
  const { t, i18n } = useTranslation();
  const create = useCreateToken();
  const [label, setLabel] = useState('');
  const [days, setDays] = useState(90);
  const [opened, setOpened] = useState(true);
  const [ops, setOps] = useState(false);
  const [now] = useState(() => Date.now());
  return (
    <form
      className={css.panel}
      aria-label={t('tokens.new')}
      onSubmit={(event) => {
        event.preventDefault();
        const scopes = ['read' as const, ...(opened ? ['read:restricted' as const] : []), ...(ops ? ['ops' as const] : [])];
        create.mutate({ label: label.trim(), days, scopes }, { onSuccess: ({ token }) => onMade(token) });
      }}
    >
      <Failed error={create.error} />
      <div className={css.fields}>
        <label className={css.field}>
          {t('tokens.name')}
          <input required maxLength={100} pattern=".*\S.*" autoFocus value={label} onChange={(e) => setLabel(e.target.value)} />
          <small>{t('tokens.nameHint')}</small>
        </label>
        <label className={css.field}>
          {t('tokens.until')}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {DAYS.map((n) => (
              <option key={n} value={n}>
                {t('tokens.days', { days: n, date: formatDay(now + n * DAY_MS, i18n.language) })}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className={css.choices}>
        <label className={css.check}>
          <input type="checkbox" checked={opened} onChange={(e) => setOpened(e.target.checked)} aria-describedby="token-opened" />
          {t('tokens.opened')}
        </label>
        <p id="token-opened">{t('tokens.provider')}</p>
        {OPERATORS.includes(me.role) && (
          <>
            <label className={css.check}>
              <input type="checkbox" checked={ops} onChange={(e) => setOps(e.target.checked)} aria-describedby="token-ops" />
              {t('tokens.ops')}
            </label>
            <p id="token-ops">{t('tokens.opsHint')}</p>
          </>
        )}
      </div>
      <div className={css.actions}>
        <button className={css.primary} disabled={create.isPending}>
          {t('tokens.create')}
        </button>
        <button type="button" className={page.button} onClick={onCancel}>
          {t('people.cancel')}
        </button>
      </div>
    </form>
  );
}

function List({ tokens, ended }: { tokens: Token[]; ended?: boolean }) {
  const { t, i18n } = useTranslation();
  const revoke = useRevokeToken();
  const sees = (scopes: string[]) =>
    [
      t(scopes.includes('read:restricted') ? 'tokens.sees.opened' : 'tokens.sees.public'),
      ...(scopes.includes('ops') ? [t('tokens.sees.ops')] : []),
    ].join(', ');
  return (
    <>
      <Failed error={revoke.error} />
      <div className={page.scroll}>
        <table className={`${page.table} ${page.stacked}`}>
          <thead>
            <tr>
              <th>{t('tokens.name')}</th>
              <th>{t('tokens.sees.title')}</th>
              <th>{t('tokens.until')}</th>
              <th>{t('tokens.used')}</th>
              {!ended && <th aria-label={t('tokens.revoke')} />}
            </tr>
          </thead>
          <tbody>
            {tokens.map((k) => (
              <tr key={k.token_id} className={ended ? css.off : undefined}>
                <td>{k.label}</td>
                <td data-head={t('tokens.sees.title')}>{sees(k.scopes)}</td>
                <td data-head={t('tokens.until')}>
                  {k.revoked_at
                    ? t('tokens.revoked', { date: formatDay(k.revoked_at, i18n.language) })
                    : k.expires_at
                      ? formatDay(k.expires_at, i18n.language)
                      : '–'}
                </td>
                <td data-head={t('tokens.used')}>{k.last_used ? formatTime(k.last_used, i18n.language) : t('people.never')}</td>
                {!ended && (
                  <td>
                    <Sure ask={t('tokens.sure')} onYes={() => revoke.mutate(k.token_id)}>
                      {t('tokens.revoke')}
                    </Sure>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function Tokens({ me }: { me: User }) {
  const { t } = useTranslation();
  const tokens = useTokens();
  const [making, setMaking] = useState(false);
  const [made, setMade] = useState<string | null>(null); // only here, and gone when the page is left
  const [now] = useState(() => Date.now());
  const { hash } = useLocation();
  const section = useRef<HTMLElement>(null);
  // the section comes with the account, after the browser has looked for the anchor
  useEffect(() => {
    if (hash === `#${ANCHOR}`) section.current?.scrollIntoView?.({ block: 'start' });
  }, [hash]);
  const good = (k: Token) => !k.revoked_at && (!k.expires_at || Date.parse(k.expires_at) > now);
  return (
    <section ref={section} id={ANCHOR} className={`${page.section} ${css.anchor}`} aria-label={t('tokens.title')}>
      <div className={css.head}>
        <div>
          <h2>{t('tokens.title')}</h2>
          <p>{t('tokens.lead')}</p>
        </div>
        {!making && !made && (
          <button type="button" className={css.primary} onClick={() => setMaking(true)}>
            {t('tokens.new')}
          </button>
        )}
      </div>
      {making && (
        <NewToken
          me={me}
          onCancel={() => setMaking(false)}
          onMade={(token) => {
            setMaking(false);
            setMade(token);
          }}
        />
      )}
      {made && <Made token={made} onDone={() => setMade(null)} />}
      <Answer query={tokens}>
        {({ items }) => {
          const now_ = items.filter(good);
          const ended = items.filter((k) => !good(k));
          return (
            <>
              {now_.length > 0 ? <List tokens={now_} /> : <p>{t('tokens.none')}</p>}
              {ended.length > 0 && (
                <details className={css.ended}>
                  <summary>{t('tokens.ended', { n: ended.length })}</summary>
                  <List tokens={ended} ended />
                </details>
              )}
            </>
          );
        }}
      </Answer>
    </section>
  );
}
