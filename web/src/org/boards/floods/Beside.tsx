// The gauges in the neighbouring municipalities, when the page has them. Their curves come only when asked for: a city has
// more than a dozen of them.
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { api, unwrap } from '../../../api/client';
import org from '../../org.module.css';
import { newestOf, useFlows, type GaugeThere, type Reach } from './data';
import { Apart } from './Scheme';
import css from './floods.module.css';
import { Waves } from './Waves';

const alone = (g: GaugeThere): Reach => ({ gauges: [g], between: [], on: null });

export function Beside({ gauges, now }: { gauges: GaugeThere[]; now: number }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const flows = useFlows(open ? gauges : [], i18n.language);
  // the levels of high water of all of them in one answer
  const ids = gauges.flatMap((g) => newestOf(g, 'discharge')?.series_id ?? []);
  const marks = useQuery({
    queryKey: ['rivers-now', ...ids],
    queryFn: () => unwrap(api.GET('/api/v1/rivers/now', { params: { query: { series_id: ids } } })),
    enabled: ids.length > 0,
    refetchInterval: 300_000,
  });
  if (gauges.length === 0) return null;
  return (
    <section className={org.card} aria-label={t('floods.beside.title')}>
      <h2>{t('floods.beside.title')}</h2>
      <Apart gauges={gauges} flows={flows.of} marks={new Map(marks.data?.items.map((x) => [x.series_id, x.marks]))} now={now} />
      {open ? (
        <div className={css.more}>
          <Waves reaches={gauges.map(alone)} flows={flows.of} now={now} />
          {flows.isError && (
            <p className={org.quiet} role="alert">
              {t('floods.waves.missing')}
            </p>
          )}
        </div>
      ) : (
        <button type="button" className={org.older} onClick={() => setOpen(true)}>
          {t('floods.beside.curves')}
        </button>
      )}
    </section>
  );
}
