// The cards of the dashboards made for the portal: what each is about, and how it is now.
import '../words';

import { useTranslation } from 'react-i18next';

import { Link } from '../../components/Link';
import { formatTime } from '../../format';
import { Icon } from '../../shell/icons';
import type { Board } from './board';
import css from './boards.module.css';

export function BoardCards({ boards }: { boards: Board[] }) {
  const { t } = useTranslation();
  return (
    <ul className={css.cards} aria-label={t('orgBoards.own')}>
      {boards.map((b) => (
        <Card key={b.name} board={b} />
      ))}
    </ul>
  );
}

function Card({ board: { name, label, icon, useNow } }: { board: Board }) {
  const { t, i18n } = useTranslation();
  const now = useNow();
  if (now.state === 'none') return null;
  return (
    <li className={css.card} data-tone={now.tone}>
      <h2>
        <Icon name={icon} />
        <Link to={`/dashboards/${name}`}>{t(label)}</Link>
      </h2>
      <p>{now.state === 'loading' ? t('state.loading') : now.state === 'failed' ? t('orgBoards.failed') : now.text}</p>
      {now.at && <small>{formatTime(now.at, i18n.language)}</small>}
    </li>
  );
}
