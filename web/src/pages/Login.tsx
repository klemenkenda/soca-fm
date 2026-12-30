// Logging in: with a password, or at Google or GitHub, which come back through the API. After the link of
// an invitation the same page lets the person choose which of them it will be.
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { Link, useGo } from '../components/Link';
import { useAcceptInvitation, useInvitation, usePasswordLogin } from '../api/accounts';
import { ApiError } from '../api/client';
import { useMe, useProviders } from '../api/queries';
import { codePath, loginUrl, returnPath, safeNext } from '../auth';
import css from '../components/account/account.module.css';
import { Card, NewPassword, Note, PROVIDERS, ProviderMark, Refusal } from '../components/account/parts';

type Done = (done: { second_factor: boolean }) => void;

/** `back`: where it leads when it stands on a page of its own, which is then the place of the page that needs it. */
export function Login({ back }: { back?: string }) {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const next = back ?? safeNext(params.get('next'));
  const me = useMe();
  const invited = params.has('invited');
  const invitation = useInvitation(invited);
  const providers = useProviders().data?.providers ?? [];
  const client = useQueryClient();
  const navigate = useGo();

  const enter: Done = ({ second_factor }) => {
    void (async () => {
      await client.resetQueries({ queryKey: ['me'] }); // the next page asks first who came
      void navigate(second_factor ? codePath(next) : next, { replace: true });
      void client.invalidateQueries(); // what a visitor was shown is not what the person sees
    })();
  };

  if (me.data && !me.data.anonymous && !invited)
    return (
      <Card title={t('login.title')}>
        <p>{t('login.already', { login: me.data.login })}</p>
        <Link to="/">{t('login.back')}</Link>
      </Card>
    );

  const held = invitation.data?.usable ? invitation.data.login : undefined;
  return (
    <>
      <Card title={held ? t('login.welcome', { login: held }) : t('login.title')}>
        {params.has('refused') && <Note level="bad">{t('login.refused')}</Note>}
        {invited && invitation.data && !held && <Note level="bad">{t('login.linkUsed')}</Note>}
        {held ? <Choose login={held} onDone={enter} /> : <WithPassword onDone={enter} />}
        {providers.length > 0 && (
          <>
            <div className={css.or}>{t('login.or')}</div>
            <ul className={css.providers}>
              {providers.map((provider) => (
                <li key={provider}>
                  <a className={css.provider} href={loginUrl(provider, returnPath(next))}>
                    <ProviderMark provider={provider} />
                    {t('login.with', { name: PROVIDERS[provider] ?? provider })}
                  </a>
                </li>
              ))}
            </ul>
          </>
        )}
      </Card>
      <p className={`${css.narrow} ${css.outside}`}>{t('login.intro')}</p>
    </>
  );
}

function WithPassword({ onDone }: { onDone: Done }) {
  const { t } = useTranslation();
  const login = usePasswordLogin();
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const wrong = login.error instanceof ApiError && login.error.status === 403;
  return (
    <form
      className={css.form}
      onSubmit={(event) => {
        event.preventDefault();
        login.mutate({ login: name, password }, { onSuccess: onDone, onError: () => setPassword('') });
      }}
    >
      {wrong ? <Note level="bad">{t('login.wrong')}</Note> : <Refusal error={login.error} />}
      <label className={css.field}>
        {t('login.name')}
        <input
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          required
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label className={css.field}>
        {t('login.password')}
        <input
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      <button className={css.primary} disabled={login.isPending}>
        {t('login.title')}
      </button>
    </form>
  );
}

function Choose({ login, onDone }: { login: string; onDone: Done }) {
  const { t } = useTranslation();
  const accept = useAcceptInvitation();
  return (
    <>
      <p className={css.intro}>{t('login.invited')}</p>
      <Refusal error={accept.error} />
      <NewPassword
        login={login}
        pending={accept.isPending}
        action={t('login.choose')}
        onSend={(password) => accept.mutate(password, { onSuccess: onDone })}
      />
    </>
  );
}
