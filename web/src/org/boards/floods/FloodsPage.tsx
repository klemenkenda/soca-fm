// The page of this dashboard with its heading and sentence, at its address in the portal. Nothing leads to it yet: the
// frame of a portal's own dashboards, with the list of them, will show `Floods` and `useNow` itself.
import { useTranslation } from 'react-i18next';

import { TabName } from '../../../components/TabName';
import { formatTime } from '../../../format';
import org from '../../org.module.css';
import { Floods } from './Floods';
import css from './floods.module.css';
import { useNow } from './useNow';

export function FloodsPage() {
  const { t, i18n } = useTranslation();
  const now = useNow();
  return (
    <>
      <TabName name={t('floods.title')} />
      <header className={org.head}>
        <h1>{t('floods.title')}</h1>
      </header>
      {now.state === 'ok' && (
        <p className={css.sentence} data-tone={now.tone}>
          {now.text} {now.at && <small>{formatTime(now.at, i18n.language)}</small>}
        </p>
      )}
      <Floods />
    </>
  );
}
