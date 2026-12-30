// One source in words: when it came, what it brings, how much of it there is and what is made with it.
import type { CSSProperties } from 'react';

import { Link } from '../../components/Link';
import { useMe } from '../../api/queries';
import { colourOf } from '../../components/catalogue/fields';
import css from './arrivals.module.css';
import type { Came } from './data';
import { useWords } from './words';

type Used = Pick<Came, 'forecasts' | 'dashboards'>;
export function Forecasts({ of }: { of: Used }) {
  const { t, forecast } = useWords();
  return (of.forecasts ?? []).map((f) => (
    <Link key={f.group} className={css.use} to={`/forecasts?group=${encodeURIComponent(f.group)}`}>
      {forecast(f.group, f.title)}
      {f.role !== 'target' && <small> {t(`arrivals.as.${f.role}`)}</small>}
    </Link>
  ));
}
export const Dashboards = ({ of }: { of: Used }) =>
  (of.dashboards ?? []).map((d) => (
    <Link key={d.slug} className={css.use} to={`/dashboards/${encodeURIComponent(d.slug)}`}>
      {d.title}
    </Link>
  ));

/** The name, a link to the page of the source for whoever may open it. */
export function Name({ source }: { source: Pick<Came, 'name' | 'title'> }) {
  const me = useMe();
  return me.data ? <Link to={`/catalogue/sources/${encodeURIComponent(source.name)}`}>{source.title}</Link> : source.title;
}

export function Card({ source, now }: { source: Came; now: number }) {
  const { t, full, field, amount, reach } = useWords();
  const size = [amount(source), reach(source, now)].filter(Boolean).join(' · ');
  return (
    <section className={css.card} style={{ '--c': colourOf(source.family) } as CSSProperties} aria-label={source.title}>
      <div>
        <p className={css.when}>
          <time dateTime={source.added_at!}>{full(source.at)}</time> · {field(source.family)}
        </p>
        <h3>
          <Name source={source} />
        </h3>
        {source.brings && <p>{source.brings}</p>}
        <p className={css.small}>{[source.publisher, size].filter(Boolean).join(' · ')}</p>
      </div>
      {!!source.forecasts?.length && (
        <div>
          <h4>{t('arrivals.forecasts')}</h4>
          <Forecasts of={source} />
        </div>
      )}
      {!!source.dashboards?.length && (
        <div>
          <h4>{t('arrivals.dashboards')}</h4>
          <Dashboards of={source} />
        </div>
      )}
    </section>
  );
}
