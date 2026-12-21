// One's own account: who it is for, its groups, the ways to log in and the password.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useAccount, useChangePassword, useLinkProvider, type User } from '../api/accounts';
import { useProviders } from '../api/queries';
import { returnPath } from '../auth';
import css from '../components/account/account.module.css';
import { NewPassword, Note, PROVIDERS, ProviderMark, Refusal } from '../components/account/parts';
import { Answer } from '../components/states';
import page from './page.module.css';

export function AccountPage() {
  const { t } = useTranslation();
  const account = useAccount();
  return (
    <>
      <h1>{t('account.title')}</h1>
      <Answer query={account}>{(me) => <Mine me={me} />}</Answer>
    </>
  );
}

function Mine({ me }: { me: User }) {
  const { t } = useTranslation();
  const providers = useProviders();
  const link = useLinkProvider(returnPath('/account'));
  const change = useChangePassword();
  const [current, setCurrent] = useState('');
  const [round, setRound] = useState(0); // a new form after each success, with nothing left in it
  const missing = (providers.data?.providers ?? []).filter((p) => !me.providers.includes(p));
  const ways = [...(me.has_password ? [t('people.password')] : []), ...me.providers.map((p) => PROVIDERS[p] ?? p)];
  return (
    <>
      <section className={page.section}>
        <dl className={page.facts}>
          <dt>{t('people.login')}</dt>
          <dd>{me.login}</dd>
          <dt>{t('people.name')}</dt>
          <dd>{me.name ?? '–'}</dd>
          <dt>{t('people.org')}</dt>
          <dd>{me.org ?? '–'}</dd>
          <dt>{t('people.role')}</dt>
          <dd>{t(`user.role.${me.role}`)}</dd>
          <dt>{t('people.groups')}</dt>
          <dd>{me.groups.map((g) => g.name).join(', ') || t('people.noGroups')}</dd>
          <dt>{t('people.ways')}</dt>
          <dd>{ways.join(', ')}</dd>
        </dl>
        {missing.length > 0 && (
          <div className={css.actions}>
            {missing.map((p) => (
              <button
                key={p}
                type="button"
                className={css.provider}
                disabled={link.isPending}
                onClick={() => link.mutate(p, { onSuccess: ({ link: to }) => window.location.assign(to) })}
              >
                <ProviderMark provider={p} />
                {t('account.connect', { name: PROVIDERS[p] ?? p })}
              </button>
            ))}
          </div>
        )}
        <Refusal error={link.error} />
      </section>
      <section className={page.section} style={{ maxWidth: 420 }}>
        <h2>{t(me.has_password ? 'account.change' : 'account.first')}</h2>
        {change.isSuccess && <Note level="good">{t('account.changed')}</Note>}
        <Refusal error={change.error} />
        <NewPassword
          key={round}
          login={me.login}
          pending={change.isPending}
          action={t('account.save')}
          first={
            me.has_password && (
              <label className={css.field}>
                {t('password.current')}
                <input
                  type="password"
                  autoComplete="current-password"
                  required
                  value={current}
                  onChange={(e) => setCurrent(e.target.value)}
                />
              </label>
            )
          }
          onSend={(password) =>
            change.mutate(
              { current: me.has_password ? current : null, new: password },
              {
                onSuccess: () => {
                  setCurrent('');
                  setRound((n) => n + 1);
                },
              },
            )
          }
        />
      </section>
    </>
  );
}
