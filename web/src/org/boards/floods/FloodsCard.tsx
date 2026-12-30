// The card that leads to this dashboard, with the sentence of now on it. A municipality without gauges has none.
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Picture } from '../../../dashboard/Picture';
import { Card } from '../../../pages/DashboardsPage';
import { useNow } from './useNow';

/** `none` stands in its place where there is nothing to show. */
export function FloodsCard({ none }: { none: ReactNode }) {
  const { t } = useTranslation();
  const now = useNow();
  if (now.state === 'loading') return null;
  if (now.state === 'none') return none;
  return (
    <Card to="/dashboards/floods" title={t('floods.title')} about={typeof now.text === 'string' ? now.text : null}>
      <Picture slug="floods" quantities={['discharge']} />
    </Card>
  );
}
