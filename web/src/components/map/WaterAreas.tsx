// The samples of drinking water by supply area, on the map of objects: the switch with the key to the marks, the lists
// of areas, and the box of a chosen one. Only for people with access to the source.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import { useQuantities } from '../../api/queries';
import { formatDay, formatNumber, plainCode } from '../../format';
import { placeName } from '../../placeName';
import { Attribution, type Credits } from '../Attribution';
import facts from './entityMap.module.css';
import css from './map.module.css';
import { howOf, linkOf, sought, type Mark, type WaterArea } from './waterAreas';
import own from './waterAreas.module.css';

const KEY: [string, Mark][] = [
  ['source', { square: false, full: true }],
  ['name', { square: false, full: false }],
  ['municipality', { square: true, full: true }],
  ['municipalityByName', { square: true, full: false }],
];

function Sign({ mark, n }: { mark: Mark; n?: number }) {
  return (
    <span className={own.mark} data-square={mark.square} data-full={mark.full} aria-hidden="true">
      {n}
    </span>
  );
}

function List({ title, areas, onPick }: { title: string; areas: WaterArea[]; onPick: (a: WaterArea) => void }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const [words, setWords] = useState('');
  const found = sought(areas, words).sort((a, b) => a.name.localeCompare(b.name, lang));
  return (
    <details className={css.asList}>
      <summary>
        {title} ({formatNumber(areas.length, lang, 0)})
      </summary>
      <input
        type="search"
        className={css.search}
        value={words}
        onChange={(e) => setWords(e.target.value)}
        placeholder={t('waterAreas.search')}
        aria-label={`${t('waterAreas.search')}: ${title}`}
      />
      {found.length === 0 && <p className={css.hint}>{t('waterAreas.noneFound')}</p>}
      <ul className={css.unplaced} aria-label={title}>
        {found.map((a) => (
          <li key={a.entity_id}>
            <button type="button" onClick={() => onPick(a)}>
              <span className={css.srcName}>{placeName(a.name, t)}</span>
              <span className={css.n}>{a.place && a.place !== a.name ? a.place : ''}</span>
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}

export function WaterAreasPanel({ areas, since, onPick }: { areas: WaterArea[]; since: number; onPick: (a: WaterArea) => void }) {
  const { t } = useTranslation();
  const placed = areas.filter((a) => howOf(a) !== 'none');
  const without = areas.filter((a) => howOf(a) === 'none');
  return (
    <>
      <p className={css.hint}>{t('waterAreas.about', { year: since })}</p>
      <ul className={own.key} aria-label={t('waterAreas.key')}>
        {KEY.map(([how, mark]) => (
          <li key={how}>
            <span>
              <Sign mark={mark} />
            </span>
            {t(`waterAreas.short.${how}`)}
          </li>
        ))}
        <li>
          <span>
            <Sign mark={{ square: false, full: true }} n={3} />
          </span>
          {t('waterAreas.numbered')}
        </li>
      </ul>
      <p className={css.hint}>{t('waterAreas.tested')}</p>
      <List title={t('waterAreas.without')} areas={without} onPick={onPick} />
      <List title={t('waterAreas.placed')} areas={placed} onPick={onPick} />
    </>
  );
}

export interface WaterChoice {
  /** all areas of the mark that was clicked, or the one chosen from a list */
  areas: WaterArea[];
  /** the one that is open; null while there is still to choose */
  open: WaterArea | null;
}

function Area({ area, since }: { area: WaterArea; since: number }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const quantities = useQuantities(lang);
  const nameOf = (code: string) => quantities.data?.get(code)?.name ?? plainCode(code);
  const url = linkOf(area.source_url);
  const how = howOf(area);
  return (
    <>
      <h2 className={css.drawerTitle}>{placeName(area.name, t)}</h2>
      <p className={css.drawerSub}>
        {t('entityType.drinking_water_area')}. <Link to={`/entities/${area.entity_id}`}>{t('waterAreas.open')}</Link>
      </p>
      <p className={own.past} role="note">
        {t('waterAreas.past')}
      </p>
      <dl className={facts.facts}>
        <div>
          <dt>{t('waterAreas.last')}</dt>
          <dd>{formatDay(area.last_sample, lang)}</dd>
        </div>
        {area.users != null && (
          <div>
            <dt>{t('waterAreas.users')}</dt>
            <dd>{formatNumber(area.users, lang, 0)}</dd>
          </div>
        )}
        <div>
          <dt>{t('waterAreas.position')}</dt>
          <dd>
            {t(`waterAreas.how.${how}`, { place: area.place ?? '', municipality: area.municipality ?? area.place ?? '' })}
            {url && (
              <>
                {' '}
                <a href={url} target="_blank" rel="noreferrer">
                  {t('waterAreas.source')}
                </a>
                {area.source_day && ` (${formatDay(area.source_day, lang)})`}
              </>
            )}
          </dd>
        </div>
      </dl>
      {area.counts.length > 0 ? (
        <>
          <table className={own.counts}>
            <caption>{t('waterAreas.counts', { year: since })}</caption>
            <tbody>
              {area.counts.map((c) => (
                <tr key={c.quantity} data-above={c.above > 0 || undefined}>
                  <th scope="row">{nameOf(c.quantity)}</th>
                  <td>{t('waterAreas.of', { above: formatNumber(c.above, lang, 0), days: formatNumber(c.days, lang, 0) })}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className={css.hint}>{t('waterAreas.countsNote')}</p>
        </>
      ) : (
        <p className={css.hint}>{t('waterAreas.noCounts', { year: since })}</p>
      )}
    </>
  );
}

export function WaterAreaDrawer({
  choice, since, credits, onOpen, onClose,
}: {
  choice: WaterChoice; since: number; credits: Credits; onOpen: (a: WaterArea | null) => void; onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { areas, open } = choice;
  return (
    <aside className={css.drawer} aria-label={t('entityMap.object')}>
      <button type="button" className={css.close} onClick={onClose} aria-label={t('map.close')}>
        ×
      </button>
      {open ? (
        <>
          {areas.length > 1 && (
            <button type="button" className={own.back} onClick={() => onOpen(null)}>
              ‹ {t('waterAreas.back', { n: areas.length })}
            </button>
          )}
          <Area area={open} since={since} />
        </>
      ) : (
        <>
          <h2 className={css.drawerTitle}>{areas[0]?.place ?? t('waterAreas.title')}</h2>
          <p className={css.drawerSub}>{t('waterAreas.choose', { count: areas.length })}</p>
          <ul className={css.seriesList} aria-label={t('waterAreas.title')}>
            {areas.map((a) => (
              <li key={a.entity_id}>
                <button type="button" onClick={() => onOpen(a)}>
                  <span>{placeName(a.name, t)}</span>
                  <span className={css.n}>{a.users != null ? t('waterAreas.usersShort', { n: formatNumber(a.users, i18n.language, 0) }) : ''}</span>
                  <span className={css.n}>{t(`waterAreas.short.${howOf(a)}`)}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <Attribution credits={credits} />
    </aside>
  );
}
