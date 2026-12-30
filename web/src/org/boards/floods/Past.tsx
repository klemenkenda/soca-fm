// The highest waters on record at a gauge. The archive has means of whole days: the river stood higher for some hours.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Attribution } from '../../../components/Attribution';
import { Answer } from '../../../components/states';
import { formatDay } from '../../../format';
import { placeName } from '../../../placeName';
import org from '../../org.module.css';
import { highWaters, useDays, type Gauge, type Place } from './data';
import { flowOf } from './useNow';
import css from './floods.module.css';

const COUNT = 8;
const DAY = 86_400_000;

export function Past({ gauges, places }: { gauges: Gauge[]; places: Map<number, Place> }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const listed = gauges.filter((g) => places.get(g.entity_id)?.days);
  const [chosen, setChosen] = useState<number | null>(null);
  const gauge = listed.find((g) => g.entity_id === chosen) ?? listed.at(-1);
  const days = useDays(gauge ? places.get(gauge.entity_id)!.days : null);
  if (!gauge) return null;
  return (
    <section className={org.card} aria-label={t('floods.past.title')}>
      <h2>{t('floods.past.title')}</h2>
      <label className={css.choose}>
        {t('floods.past.gauge')}{' '}
        <select value={gauge.entity_id} onChange={(e) => setChosen(Number(e.target.value))}>
          {listed.map((g) => <option key={g.entity_id} value={g.entity_id}>{placeName(g.name, t)}</option>)}
        </select>
      </label>
      <Answer query={days}>
        {(d) => {
          const values = d.series[0]?.values ?? [];
          const found = highWaters(d.first, values, COUNT);
          if (found.length === 0) return <p className={org.quiet}>{t('state.noData')}</p>;
          const last = values.findLastIndex((v) => v != null);
          return (
            <>
              <ol className={css.past}>
                {found.map((h) => (
                  <li key={h.day}>
                    <span>{formatDay(h.day, lang)}</span>
                    <i style={{ width: `${(h.value / found[0]!.value) * 100}%` }} />
                    <b>{flowOf(h.value, lang)}</b>
                  </li>
                ))}
              </ol>
              <p className={org.quiet}>{t('floods.past.note', { from: formatDay(d.first, lang), to: formatDay(Date.parse(d.first) + last * DAY, lang) })}</p>
            </>
          );
        }}
      </Answer>
      <Attribution credits={days.data?.attribution} />
    </section>
  ); // prettier-ignore
}
