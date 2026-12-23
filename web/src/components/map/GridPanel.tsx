// The panel beside the map of the electricity grid: what the marks mean, and the same things as lists.
import { useTranslation } from 'react-i18next';

import { useMapGrid } from '../../api/queries';
import { formatNumber } from '../../format';
import { placeName } from '../../placeName';
import { Attribution } from '../Attribution';
import { Answer } from '../states';
import own from './entityMap.module.css';
import { KEY_MW, lineColourOf, lineName, lineWidthOf, plantSize, powerOf, VOLTAGES } from './grid';
import css from './map.module.css';
import { PlantSign } from './PlantSign';
import { PLANT_KINDS } from './plants';

export function GridPanel({ chosen, onPick }: { chosen: number | null; onPick: (id: number) => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const grid = useMapGrid(true);
  const n = (x: number) => formatNumber(x, lang, 0);
  return (
    <Answer query={grid}>
      {(data) => (
        <>
          <p className={`${css.hint} ${own.gridAbout}`}>{t('grid.about')}</p>
          <section className={css.block} aria-label={t('grid.lines')}>
            <h2>{t('grid.lines')}</h2>
            <ul className={own.gridKey}>
              {[...VOLTAGES].reverse().map((kv) => (
                <li key={kv}>
                  <svg width="30" height="14" aria-hidden="true">
                    <line x1="1" x2="29" y1="7" y2="7" stroke={lineColourOf(kv)} strokeWidth={lineWidthOf(kv)} />
                  </svg>
                  <span className={css.srcName}>{t('grid.kv', { kv })}</span>
                </li>
              ))}
              <li>
                <svg width="30" height="14" aria-hidden="true">
                  <circle cx="15" cy="7" r="3.6" fill="var(--panel-solid)" stroke="var(--fg)" strokeWidth="1.4" />
                </svg>
                <span className={css.srcName}>{t('grid.substations')}</span>
                <span className={css.n}>{n(data.substations.length)}</span>
              </li>
            </ul>
            <p className={css.hint}>{t('grid.pieces')}</p>
          </section>
          <section className={css.block} aria-label={t('grid.plants')}>
            <h2>{t('grid.plants')}</h2>
            <ul className={own.gridKey}>
              {PLANT_KINDS.filter((k) => data.plants.some((p) => p.plant_kind === k)).map((k) => (
                <li key={k}>
                  <PlantSign kind={k} />
                  <span className={css.srcName}>{t(`plantKinds.${k}`)}</span>
                  <span className={css.n}>{n(data.plants.filter((p) => p.plant_kind === k).length)}</span>
                </li>
              ))}
            </ul>
            <div className={own.gridSizes}>
              {KEY_MW.map((mw) => (
                <span key={mw}>
                  <i style={{ width: plantSize(mw), height: plantSize(mw) }} aria-hidden="true" />
                  {t('entityMap.megawatts', { n: n(mw) })}
                </span>
              ))}
              {data.plants.some((p) => p.power_mw == null) && (
                <span>
                  <i style={{ width: plantSize(null), height: plantSize(null) }} data-unknown="1" aria-hidden="true" />
                  {t('grid.noPower')}
                </span>
              )}
            </div>
            <p className={css.hint}>{t('grid.onlyLarge')}</p>
          </section>
          {/* the same for the keyboard and screen readers, to whom a line on a map says nothing */}
          <details className={css.asList}>
            <summary>{t('grid.plantList')}</summary>
            <ul className={css.unplaced}>
              {[...data.plants]
                .sort((a, b) => (b.power_mw ?? -1) - (a.power_mw ?? -1) || a.name.localeCompare(b.name, lang))
                .map((p) => (
                  <li key={p.entity_id}>
                    <button type="button" aria-pressed={p.entity_id === chosen} onClick={() => onPick(p.entity_id)}>
                      <span className={css.srcName}>{placeName(p.name, t)}</span>
                      <span className={css.n}>{powerOf(t, lang, { power_mw: p.power_mw })}</span>
                    </button>
                  </li>
                ))}
            </ul>
          </details>
          <details className={css.asList}>
            <summary>{t('grid.lineList')}</summary>
            <ul className={css.unplaced}>
              {[...data.lines]
                .sort((a, b) => (b.voltage_kv ?? 0) - (a.voltage_kv ?? 0) || lineName(t, a).localeCompare(lineName(t, b), lang))
                .map((l) => (
                  <li key={l.entity_id}>
                    <button type="button" aria-pressed={l.entity_id === chosen} onClick={() => onPick(l.entity_id)}>
                      <span className={css.srcName}>{lineName(t, l)}</span>
                      <span className={css.n}>{l.voltage_kv ? t('grid.kv', { kv: l.voltage_kv }) : ''}</span>
                    </button>
                  </li>
                ))}
            </ul>
          </details>
          <Attribution credits={data.attribution} />
        </>
      )}
    </Answer>
  );
}
