// For operators: where the records are, from the sources to what a user may see, as a flow diagram.
import { useTranslation } from 'react-i18next';

import { Link } from '../../components/Link';
import { EVERY, useOpsFlow } from '../../api/queries';
import { colourOf, FAMILIES, familyOf, type Family } from '../../components/catalogue/fields';
import { OpsTabs } from '../../components/ops/parts';
import ops from '../../components/ops/ops.module.css';
import { Sankey } from '../../components/ops/Sankey';
import { Answer } from '../../components/states';
import { formatCount, formatNumber, plainCode } from '../../format';
import css from '../page.module.css';

export function OpsFlow() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const flow = useOpsFlow();
  const nameOf = (id: string) => {
    const [group = '', code = ''] = id.split(':');
    return t(`ops.flow.${group}.${code}`, { defaultValue: plainCode(code) });
  };
  const full = (n: number | null | undefined) => (n == null ? '–' : formatNumber(n, lang, 0));
  const heads = [0, 1, 2, 3, 4].map((c) => t(`ops.flow.column.${c}`));

  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: flow.dataUpdatedAt, every: EVERY.flow, fetching: flow.isFetching }} />
      <section className={css.section}>
        <h2>{t('ops.flow.title')}</h2>
        <p className={css.hint} style={{ marginBottom: 18 }}>
          {t('ops.flow.lead')}
        </p>
        <Answer query={flow}>
          {(data) => {
            const f = data.facts;
            // a band is drawn per family of fields: weather and weather models are one colour
            const carried = new Map<string, { source: string; target: string; group: Family; records: number }>();
            for (const l of data.links) {
              const group = familyOf(l.domain);
              const key = `${l.source}>${l.target}>${group}`;
              const band = carried.get(key) ?? { source: l.source, target: l.target, group, records: 0 };
              band.records += l.records;
              carried.set(key, band);
            }
            const bands = [...carried.values()];
            const legend = FAMILIES.filter((family) => bands.some((b) => b.group === family)).map((family) => ({
              key: family,
              name: t(`field.${family}`),
              colour: colourOf(family),
            }));
            return (
              <>
                <div className={css.card}>
                  <dl className={ops.flowFacts}>
                    <div>
                      <dt>{t('ops.flow.fact.sources')}</dt>
                      <dd>
                        {full(f.sources_with_records)}
                        <small>{t('ops.flow.fact.ofSources', { count: f.sources })}</small>
                      </dd>
                    </div>
                    <div>
                      <dt>{t('ops.flow.fact.collected')}</dt>
                      <dd title={full(f.collected)}>
                        {formatCount(f.collected, lang)}
                        <small>{t('ops.flow.fact.inSeries', { series: full(f.series) })}</small>
                      </dd>
                    </div>
                    <div>
                      <dt>{t('ops.flow.fact.waiting')}</dt>
                      <dd title={full(f.waiting)}>
                        {`≈ ${formatCount(f.waiting, lang)}`}
                        <small>{t('ops.flow.fact.guess')}</small>
                      </dd>
                    </div>
                    <div>
                      <dt>{t('ops.flow.fact.parts')}</dt>
                      <dd>
                        {f.parts_planned > 0 ? `${formatNumber((100 * f.parts_done) / f.parts_planned, lang, 1)} %` : '–'}
                        <small>
                          {t('ops.flow.fact.ofParts', { done: full(f.parts_done), planned: full(f.parts_planned) })}
                        </small>
                      </dd>
                    </div>
                    <div>
                      <dt>{t('ops.flow.fact.hourly')}</dt>
                      <dd title={full(f.hourly)}>
                        {f.hourly == null ? '–' : formatCount(f.hourly, lang)}
                        <small>{t('ops.flow.fact.daily', { rows: f.daily == null ? '–' : formatCount(f.daily, lang) })}</small>
                      </dd>
                    </div>
                  </dl>
                  <Sankey
                    nodes={data.nodes}
                    links={bands}
                    heads={heads}
                    legend={legend}
                    guessed="step:waiting"
                    nameOf={nameOf}
                    say={(n) => formatCount(n, lang)}
                    label={t('ops.flow.title')}
                  />
                  <p className={css.hint}>{t('ops.flow.note')}</p>
                  {f.waiting_unknown.length > 0 && (
                    <p className={css.hint}>{t('ops.flow.noGuess', { list: f.waiting_unknown.join('; ') })}</p>
                  )}
                </div>

                <div className={css.group}>
                  <h3>{t('ops.flow.stages')}</h3>
                  <div className={css.scroll}>
                    <table className={css.table}>
                      <thead>
                        <tr>
                          <th>{t('ops.flow.stage')}</th>
                          <th>{t('ops.flow.what')}</th>
                          <th className={css.num}>{t('ops.flow.records')}</th>
                          <th className={css.num}>{t('ops.flow.share')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.nodes.map((n) => (
                          <tr key={n.id}>
                            <td>{heads[n.column]}</td>
                            <td>{nameOf(n.id)}</td>
                            <Count n={n.records} />
                            <td className={css.num}>
                              {n.column < 2 || f.collected <= 0
                                ? `${formatNumber((100 * n.records) / Math.max(1, f.collected + f.waiting), lang, 1)} %`
                                : `${formatNumber((100 * n.records) / f.collected, lang, 1)} %`}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className={css.group}>
                  <h3>{t('ops.flow.bySource')}</h3>
                  <div className={css.scroll}>
                    <table className={css.table}>
                      <thead>
                        <tr>
                          <th>{t('series.source')}</th>
                          <th>{t('ops.flow.column.1')}</th>
                          <th className={css.num}>{t('ops.flow.parts')}</th>
                          <th className={css.num}>{t('ops.flow.step.waiting')}</th>
                          <th className={css.num}>{t('ops.flow.store.db')}</th>
                          <th className={css.num}>{t('ops.flow.store.lake')}</th>
                          <th className={css.num}>{t('ops.flow.store.event')}</th>
                          <th className={css.num}>{t('ops.flow.store.register')}</th>
                          <th className={css.num}>{t('ops.flow.series')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.sources.map((s) => (
                          <tr key={s.source}>
                            <td>
                              {s.source}
                              <span className={css.sub}>{nameOf(`domain:${s.domain}`)}</span>
                            </td>
                            <td>
                              {s.step === 'downloading' ? <Link to="/ops/history">{nameOf(`step:${s.step}`)}</Link> : nameOf(`step:${s.step}`)}
                            </td>
                            <td className={css.num}>
                              {s.parts_planned ? `${full(s.parts_done)} / ${full(s.parts_planned)}` : ''}
                            </td>
                            <td className={css.num}>{s.waiting > 0 ? `≈ ${formatCount(s.waiting, lang)}` : ''}</td>
                            <Count n={s.db} />
                            <Count n={s.lake} />
                            <Count n={s.events} />
                            <Count n={s.registers} />
                            <Count n={s.series} />
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            );
          }}
        </Answer>
      </section>
    </>
  );
}

/** A count in a table: 1.94M from a million on, all its digits in the title. */
function Count({ n }: { n: number | null | undefined }) {
  const { i18n } = useTranslation();
  return (
    <td className={css.num} title={n == null ? undefined : formatNumber(n, i18n.language, 0)}>
      {n == null ? '–' : formatCount(n, i18n.language)}
    </td>
  );
}
