// The small button that starts the demonstration. It is there only for whoever may see such a day, and not while
// something grave stands on the live board.
import { useTranslation } from 'react-i18next';

import { useAlerts, useDemoDays } from '../../../api/queries';
import { isUrgent } from '../live';
import css from './button.module.css';

export function DemoButton({ onStart }: { onStart: (code: string) => void }) {
  const { t, i18n } = useTranslation();
  const day = useDemoDays().data?.items[0];
  const urgent = useAlerts(['hazard'], i18n.language).data?.items.some(isUrgent);
  if (!day || urgent) return null;
  return (
    <button type="button" className={css.start} title={t('board.demo.hint')} onClick={() => onStart(day.code)}>
      {t('board.demo.start')}
    </button>
  );
}
