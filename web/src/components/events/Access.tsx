// Who may not see interventions, road events or power cuts must not read an empty list as "nothing goes on": the page
// says that it speaks of what they may see, and who sees the rest. The words are the same whether something is hidden
// at the moment or not, so they give nothing away.
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { Link } from '../Link';
import { useMe, useSources } from '../../api/queries';
import css from './events.module.css';

const CLOSED = ['sos112', 'nap', 'power_cuts'];

/** Whether the reader lacks one of the closed sources; until that is known, as if they did. */
export function useLimited(): boolean {
  const { i18n } = useTranslation();
  const sources = useSources(i18n.language);
  return !CLOSED.every((name) => sources.data?.items.some((s) => s.name === name));
}

type Empty = 'now' | 'coming' | 'over' | 'important' | 'incidents';

/** The words of an empty list: `all` for who sees everything, else that it is only empty as far as they may see. */
export function useNothing(): (what: Empty, all: string) => string {
  const { t } = useTranslation();
  const limited = useLimited();
  const anonymous = useMe().data?.anonymous ?? true;
  return (what, all) => (limited ? t(`notSeen.none.${what}`, { among: t(anonymous ? 'notSeen.public' : 'notSeen.yours') }) : all);
}

export function AccessNote() {
  const { t } = useTranslation();
  const limited = useLimited();
  const me = useMe();
  const { pathname, search } = useLocation();
  if (!limited) return null;
  return (
    <p className={css.access}>
      {t('notSeen.who')}
      {me.data?.anonymous && (
        <>
          {' '}
          <Link to={`/login?next=${encodeURIComponent(pathname + search)}`}>{t('notSeen.login')}</Link>
        </>
      )}
    </p>
  );
}
