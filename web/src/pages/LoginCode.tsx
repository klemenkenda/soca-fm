// The second factor: the code of an authenticator app, and at the first login the key to put into it.
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Navigate, useNavigate, useSearchParams } from 'react-router';

import { useGiveCode, useSecondFactor } from '../api/accounts';
import { ApiError } from '../api/client';
import { safeNext } from '../auth';
import css from '../components/account/account.module.css';
import { Card, Note } from '../components/account/parts';
import { Answer } from '../components/states';

export function LoginCode() {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const next = safeNext(params.get('next'));
  const factor = useSecondFactor();
  const give = useGiveCode();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [code, setCode] = useState('');

  if (factor.error instanceof ApiError && factor.error.status === 401)
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  return (
    <Card title={t('secondFactor.title')}>
      <Answer query={factor}>
        {({ state, key, uri }) => {
          if (state === 'none' || state === 'ok') return <Navigate to={next} replace />;
          return (
            <>
              <p className={css.intro}>{t(state === 'enrol' ? 'secondFactor.enrol' : 'secondFactor.due')}</p>
              {key && uri && (
                <>
                  <code className={css.key} aria-label={t('secondFactor.key')}>
                    {key.match(/.{1,4}/g)!.join(' ')}
                  </code>
                  <p>
                    <a href={uri}>{t('secondFactor.open')}</a>
                  </p>
                </>
              )}
              {give.isError && <Note level="bad">{t('secondFactor.wrong')}</Note>}
              <form
                className={css.form}
                onSubmit={(event) => {
                  event.preventDefault();
                  give.mutate(code, {
                    onSuccess: async () => {
                      await client.resetQueries({ queryKey: ['me'] });
                      void navigate(next, { replace: true });
                      void client.invalidateQueries();
                    },
                    onError: () => setCode(''),
                  });
                }}
              >
                <label className={`${css.field} ${css.code}`}>
                  {t('secondFactor.code')}
                  <input
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    pattern="[0-9 ]{6,7}"
                    maxLength={7}
                    required
                    autoFocus
                    value={code}
                    onChange={(e) => setCode(e.target.value)}
                  />
                </label>
                <button className={css.primary} disabled={give.isPending}>
                  {t('secondFactor.send')}
                </button>
              </form>
            </>
          );
        }}
      </Answer>
    </Card>
  );
}
