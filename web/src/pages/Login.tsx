// The ways to log in. The login itself happens at Google or GitHub and comes back through the API.
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router';

import { useMe, useProviders } from '../api/queries';
import { loginUrl, safeNext } from '../auth';
import { Answer } from '../components/states';
import css from './Login.module.css';

const NAMES: Record<string, string> = { google: 'Google', github: 'GitHub' };

export function Login() {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const next = safeNext(params.get('next'));
  const me = useMe();
  const providers = useProviders();
  // The API returns to a path of the site, so the application's own address goes in front.
  const back = import.meta.env.BASE_URL.replace(/\/$/, '') + next;

  return (
    <div className={css.login}>
      <h1>{t('login.title')}</h1>
      {me.data && !me.data.anonymous ? (
        <>
          <p>{t('login.already', { login: me.data.login })}</p>
          <p>
            <Link to="/">{t('login.back')}</Link>
          </p>
        </>
      ) : (
        <>
          <p className={css.intro}>{t('login.intro')}</p>
          <Answer query={providers}>
            {(data) =>
              data.providers.length === 0 ? (
                <p>{t('login.none')}</p>
              ) : (
                <ul className={css.providers}>
                  {data.providers.map((provider) => (
                    <li key={provider}>
                      <a className={css.provider} href={loginUrl(provider, back)}>
                        {t('login.with', { name: NAMES[provider] ?? provider })}
                      </a>
                    </li>
                  ))}
                </ul>
              )
            }
          </Answer>
        </>
      )}
    </div>
  );
}
