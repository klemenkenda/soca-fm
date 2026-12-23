// What is missing of one source or at one place, for operators, over the last 31 days. Nothing missing: one line; not
// counted: nothing at all.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useOpsMissing, useOpsMissingAt } from '../../api/queries';
import page from '../../pages/page.module.css';
import css from './missing.module.css';
import { Axis, MissingRow, useSourceName } from './MissingRows';
import { MissingStrip } from './MissingStrip';

export type Here = { source: string } | { place: number; nameOf: (series: number) => string | undefined };

export default function MissingHere(here: Here) {
  return 'source' in here ? <OfSource {...here} /> : <AtPlace {...here} />;
}

function OfSource({ source }: { source: string }) {
  const { t } = useTranslation();
  const missing = useOpsMissing('month');
  const nameOf = useSourceName();
  const [open, setOpen] = useState<string>();
  const data = missing.data;
  const judged = data?.rows.filter((r) => r.source === source && (r.due > 0 || r.fetching)) ?? [];
  const rows = judged.filter((r) => !r.complete);
  if (!data || judged.length === 0) return null;
  return (
    <section className={page.section}>
      <h2>{t('opsMissing.title')}</h2>
      {rows.length === 0 ? <p className={page.hint}>{t('opsMissing.wellHere')}</p> : (
        <div className={`${css.root} ${css.card}`}>
          <div>
            <Axis starts={data.starts} unit={data.unit} />
            {rows.map((r) => (
              <MissingRow key={r.feed} row={r} name={nameOf(r)} starts={data.starts} unit={data.unit} open={open === r.feed} onToggle={() => setOpen(open === r.feed ? undefined : r.feed)} />
            ))}
          </div>
        </div>
      )}
      <p className={page.hint}><Link to="/ops/missing">{t('opsMissing.all')}</Link></p>
    </section>
  );
}

function AtPlace({ place, nameOf }: { place: number; nameOf: (series: number) => string | undefined }) {
  const { t } = useTranslation();
  const { data } = useOpsMissingAt(place);
  if (!data || data.judged === 0) return null;
  return (
    <section className={page.section}>
      <h2>{t('opsMissing.title')}</h2>
      {data.series.length === 0 ? <p className={page.hint}>{t('opsMissing.wellHere')}</p> : (
        <div className={`${css.root} ${css.card}`}>
          <div>
            <Axis starts={data.starts} unit="day" />
            {data.series.map((s) => {
              const name = nameOf(s.series_id) ?? s.key;
              return (
                <div key={s.series_id} className={css.row} data-sub>
                  <span className={css.place}><Link to={`/series/${s.series_id}`}>{name}</Link></span>
                  <MissingStrip starts={data.starts} cells={s.cells} unit="day" label={name} single absent={(start) => (s.waiting.includes(start) ? 'wait' : 'ok')} />
                  <span />
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
