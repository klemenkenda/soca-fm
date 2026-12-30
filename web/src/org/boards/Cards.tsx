// The cards of the dashboards made for the portal: what each is about, and how it is now.
import '../words';

import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Link } from '../../components/Link';
import { formatTime } from '../../format';
import { Icon } from '../../shell/icons';
import type { Board } from './board';
import css from './boards.module.css';

/** `none` stands in their place where the municipality has the data of none of them. */
export function BoardCards({ boards, none }: { boards: Board[]; none: ReactNode }) {
  const { t } = useTranslation();
  const [without, setWithout] = useState<Record<string, boolean>>({});
  const say = useCallback((name: string, empty: boolean) => setWithout((before) => ({ ...before, [name]: empty })), []);
  if (boards.length === 0) return none;
  return (
    <>
      {boards.every((b) => without[b.name]) && none}
      <ul className={css.cards} aria-label={t('orgBoards.own')}>
        {boards.map((b) => (
          <Card key={b.name} board={b} say={say} />
        ))}
      </ul>
    </>
  );
}

function Card({ board: { name, label, icon, useNow }, say }: { board: Board; say: (name: string, empty: boolean) => void }) {
  const { t, i18n } = useTranslation();
  const now = useNow();
  const empty = now.state === 'none';
  useEffect(() => say(name, empty), [say, name, empty]);
  if (empty) return null;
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
