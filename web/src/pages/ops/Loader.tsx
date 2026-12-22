// For operators: what the loader took into the database lately, by source and file by file.
import { useTranslation } from 'react-i18next';

import { EVERY, useOpsIngest } from '../../api/queries';
import ops from '../../components/ops/ops.module.css';
import { OpsTabs } from '../../components/ops/parts';
import { Answer } from '../../components/states';
import { Value } from '../../components/Value';
import { formatCount, formatNumber, formatTime } from '../../format';
import css from '../page.module.css';

export function OpsLoader() {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const ingest = useOpsIngest();

  return (
    <>
      <h1>{t('ops.title')}</h1>
      <OpsTabs refresh={{ at: ingest.dataUpdatedAt, every: EVERY.ingest, fetching: ingest.isFetching }} />
      <section className={css.section}>
        <h2>{t('ops.loader')}</h2>
        <Answer query={ingest}>
          {(data) => {
            const minutes = (data.loader_lag_s ?? 0) >= 120;
            // the busiest first; the ones without a new file are named under the table
            const active = data.sources.filter((s) => s.files > 0).sort((a, b) => b.failed - a.failed || b.rows_loaded - a.rows_loaded);
            const silent = data.sources.filter((s) => s.files === 0).map((s) => s.source);
            return (
              <>
                <div className={css.card}>
                  <Value
                    label={t('situation.lag')}
                    // seconds are read up to two minutes
                    value={minutes ? data.loader_lag_s! / 60 : data.loader_lag_s}
                    unit={minutes ? 'min' : t('unit.second')}
                    time={data.last_loaded}
                    staleAfterS={300}
                    maxDigits={0}
                  />
                </div>
                <div className={css.group}>
                  <h3>{t('ops.lastDay')}</h3>
                  <div className={css.scroll}>
                    <table className={`${css.table} ${ops.table}`}>
                      <thead>
                        <tr>
                          <th>{t('series.source')}</th>
                          <th className={css.num}>{t('ops.files')}</th>
                          <th className={css.num}>{t('ops.rows')}</th>
                          <th className={css.num}>{t('ops.failed')}</th>
                          <th>{t('ops.lastLoaded')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {active.map((source) => (
                          <tr key={source.source}>
                            <td>{source.source}</td>
                            <td className={css.num}>{formatNumber(source.files, lang)}</td>
                            <td className={css.num} title={formatNumber(source.rows_loaded, lang)}>{formatCount(source.rows_loaded, lang)}</td>
                            <td className={css.num}>
                              {source.failed > 0 ? (
                                <span className={css.chip} data-level="critical">{formatNumber(source.failed, lang)}</span>
                              ) : (
                                formatNumber(0, lang)
                              )}
                            </td>
                            <td className={ops.short}>{source.last_loaded ? formatTime(source.last_loaded, lang) : ''}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {silent.length > 0 && <p className={`${css.hint} ${ops.under}`}>{t('ops.noFiles', { list: silent.join(', ') })}</p>}
                </div>
                <div className={css.group}>
                  <h3>{t('ops.recentFiles')}</h3>
                  <div className={css.scroll}>
                    <table className={`${css.table} ${ops.table}`}>
                      <thead>
                        <tr>
                          <th>{t('ops.file')}</th>
                          <th>{t('ops.state')}</th>
                          <th className={css.num}>{t('ops.rows')}</th>
                          <th>{t('ops.lastLoaded')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.files.map((file) => (
                          <tr key={file.file_id}>
                            <td>
                              <span className={css.key}>{file.path}</span>
                              {file.error && <span className={css.sub}>{file.error}</span>}
                            </td>
                            <td>
                              <span className={css.chip} data-level={file.status === 'failed' ? 'critical' : file.status === 'loaded' ? 'ok' : undefined}>
                                {t(`ops.fileStates.${file.status}`, { defaultValue: file.status })}
                              </span>
                            </td>
                            <td className={css.num}>{file.rows_loaded == null ? '' : formatCount(file.rows_loaded, lang)}</td>
                            <td className={ops.short}>{formatTime(file.loaded_at, lang)}</td>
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
