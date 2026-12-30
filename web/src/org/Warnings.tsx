// The warnings for the municipality, and beside it when the neighbours are added: ARSO's official ones, those that our
// rules opened from what is measured there, what the forecasts expect, and those that are over.
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useAlertList, useExpected, useMe, useQuantities, type Alert, type AlertFilter } from '../api/queries';
import { hasRole } from '../auth';
import { AlertKey } from '../components/alerts/AlertKey';
import { AlertList } from '../components/alerts/AlertList';
import { OfficialList } from '../components/alerts/OfficialWarnings';
import { Attribution } from '../components/Attribution';
import { centreOf, within } from '../components/board/marks';
import { Failed, Loading } from '../components/states';
import { plainCode } from '../format';
import { useNow } from '../hooks';
import { AlertRow, incidents } from '../pages/AlertsPage';
import rows from '../pages/AlertsPage.module.css';
import { areaAt, nearby, useOrg, type Org } from './context';
import css from './org.module.css';

/** Past ones at first, and with every click so many more. */
const PAST = 10;

export function OrgWarnings() {
  const { t } = useTranslation();
  const org = useOrg();
  // ARSO warns for whole regions: a municipality is warned when its middle lies in one, as on the first page
  const middles = [org.municipality, ...org.neighbours].map((a) => centreOf(a.geometry)).filter((p) => p !== null);
  return (
    <>
      <p className={css.lead}>{t('org.warnings.lead')}</p>
      <div className={rows.pair}>
        <section className={rows.card} aria-labelledby="org-official">
          <h2 id="org-official">{t('official.title')}</h2>
          <OfficialList keep={(o) => middles.some(([lon, lat]) => within(lon, lat, o.geometry))} />
        </section>
        <Coming />
      </div>
      <section className={rows.card} aria-labelledby="org-open">
        <h2 id="org-open">{t('org.warnings.open')}</h2>
        <p className={rows.count}>{t('org.warnings.covers')}</p>
        <Alerts key={org.ids.join()} state="open" none={t('org.warnings.noOpen')} />
      </section>
      <section className={rows.card} aria-labelledby="org-past">
        <h2 id="org-past">{t('org.warnings.past')}</h2>
        <Alerts key={org.ids.join()} state="closed" none={t('org.warnings.noPast')} />
      </section>
    </>
  );
}

function Coming() {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const expected = useExpected(i18n.language, org.ids);
  const items = nearby(org, expected.data?.items ?? []).map((x) => x.item);
  return (
    <section className={rows.card} aria-labelledby="org-expected">
      <h2 id="org-expected">{t('expected.title')}</h2>
      {expected.isPending ? (
        <Loading />
      ) : expected.isError ? (
        <Failed onRetry={() => void expected.refetch()} />
      ) : items.length === 0 ? (
        <p className={css.quiet}>{t('expected.none')}</p>
      ) : (
        <AlertList items={items} />
      )}
    </section>
  );
}

/** Its own first, then those of each neighbour under its name. One that lies in none of the drawn borders, which are a
 * little simplified, is not left out: the API has said that it belongs here. */
function byArea(org: Org, items: Alert[]): { name: string | null; items: Alert[] }[] {
  const areas = [org.municipality, ...org.neighbours];
  const at = new Map(items.map((a) => [a, areaAt(org, a)]));
  return [
    ...areas.map((area) => ({ name: area === org.municipality ? null : area.name, items: items.filter((a) => at.get(a) === area) })),
    { name: '', items: items.filter((a) => !at.get(a)) },
  ].filter((g) => g.items.length > 0);
}

function Alerts({ state, none }: { state: AlertFilter['state']; none: string }) {
  const { t, i18n } = useTranslation();
  const lang = i18n.language;
  const org = useOrg();
  const now = useNow();
  const operator = hasRole(useMe().data, 'operator');
  const quantities = useQuantities(lang);
  const list = useAlertList({ state, classes: ['hazard'], min_level: 'warning', municipality: org.ids }, lang);
  const [opened, setOpened] = useState<number | null>(null);
  const [shown, setShown] = useState(PAST);
  if (list.isPending) return <Loading />;
  if (list.isError) return <Failed onRetry={() => void list.refetch()} />;
  const items = list.data.pages.flatMap((p) => p.items);
  if (items.length === 0) return <p className={css.quiet}>{none}</p>;
  const row = ({ lead: a, others }: ReturnType<typeof incidents>[number]) => (
    <AlertRow
      key={a.alert_id}
      alert={a}
      others={others}
      open={opened === a.alert_id}
      onToggle={() => setOpened((o) => (o === a.alert_id ? null : a.alert_id))}
      operator={operator}
      quantity={a.quantity ? (quantities.data?.get(a.quantity)?.name ?? plainCode(a.quantity)) : null}
      now={now}
    />
  );
  const past = state === 'closed';
  const all = past ? incidents(items) : [];
  const more = () => {
    setShown(shown + PAST);
    if (list.hasNextPage && all.length < shown + 2 * PAST) void list.fetchNextPage();
  };
  return (
    <>
      {past ? (
        // in the order of time, whichever municipality: the title says the place
        <ul className={rows.list}>{all.slice(0, shown).map(row)}</ul>
      ) : (
        <>
          <AlertKey all={false} />
          {byArea(org, items).map((g) => (
            <div key={g.name ?? 'own'} className={css.area}>
              {g.name !== null && <h3>{g.name || t('org.warnings.border')}</h3>}
              <ul className={rows.list}>{incidents(g.items).map(row)}</ul>
            </div>
          ))}
        </>
      )}
      {(past ? all.length > shown || list.hasNextPage : list.hasNextPage) && (
        <button type="button" className={css.older} onClick={past ? more : () => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
          {t('list.more')}
        </button>
      )}
      <Attribution credits={list.data.pages.flatMap((p) => p.attribution ?? [])} />
    </>
  );
}
