// Alerts in few lines, each with its icon and a link to its place on the map.
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import type { Alert } from '../../api/queries';
import { useNow } from '../../hooks';
import css from '../overview/overview.module.css';
import { AlertIcon } from './AlertIcon';
import { detailOf, glyphOf, shapeOf, titleOfAlert } from './kinds';

export function AlertList({ items }: { items: Alert[] }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const now = useNow();
  return (
    <ul className={css.alerts}>
      {items.map((a) => (
        <li key={a.alert_id}>
          <AlertIcon shape={shapeOf(a)} glyph={glyphOf(a)} level={a.level} expected={!!a.expected} />
          <span className={css.alertText}>
            {a.entity_id != null ? <Link to={`/map?place=${a.entity_id}`}>{titleOfAlert(a, t)}</Link> : titleOfAlert(a, t)}
            <small>
              {a.expected ? t('expected.short') : t(`chart.level.${a.level}`)}, {detailOf(a, t, lang, now)}
            </small>
          </span>
        </li>
      ))}
    </ul>
  );
}
