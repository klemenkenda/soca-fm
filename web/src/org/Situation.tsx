// The situation board (`pages/Board.tsx`) for the municipality, with its neighbours when they are added: the same rules and marks, and of
// what goes on only what is there.
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { useMapRoads } from '../api/queries';
import { Attribution } from '../components/Attribution';
import css from '../components/board/board.module.css';
import { useLive, type BoardData } from '../components/board/live';
import { centreOf, within } from '../components/board/marks';
import { viewOf } from '../components/overview/geo';
import { Loading } from '../components/states';
import { useNarrow } from '../hooks';
import { BoardPicture } from '../pages/Board';
import { areaAt, useOrg, type Org } from './context';
import own from './org.module.css';

/** Of what the board has, that of the municipality and of those neighbours that are shown. */
export function cutTo(data: BoardData, org: Org): BoardData {
  const areas = [org.municipality, ...org.neighbours];
  const ids = new Set(org.ids);
  const here = (at: { lon?: number | null; lat?: number | null }) => areaAt(org, at) !== null;
  const middles = areas.map((a) => centreOf(a.geometry)).filter((c) => c !== null);
  const cuts = data.power?.cuts.filter(here) ?? [];
  const cutEvents = new Set(cuts.map((c) => c.e.event_id));
  return {
    ...data,
    alerts: data.alerts.filter((a) => here(a.alert)),
    expected: data.expected.filter((a) => here(a.alert)),
    events: data.events.filter(here),
    // a warning is for a region: it stands in the first of the municipalities it covers, since its own middle is elsewhere
    official: data.official.flatMap((o) => {
      const at = middles.find(([lon, lat]) => within(lon, lat, o.geometry));
      return at ? [{ ...o, lon: at[0], lat: at[1] }] : [];
    }),
    loads: new Map([...data.loads].filter(([id]) => ids.has(id))),
    nowAtRisk: data.nowAtRisk.filter((r) => ids.has(r.row.municipality_id ?? 0)),
    power: data.power && { ...data.power, cuts, items: data.power.items.filter((c) => cutEvents.has(c.e.event_id)) },
    road: data.road?.filter(here),
  };
}

export function OrgSituation() {
  const { t } = useTranslation();
  return (
    <>
      <p className={own.lead}>{t('org.situation.lead')}</p>
      <Now />
    </>
  );
}

/** The board alone, which the first page has too. */
export function Now() {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const narrow = useNarrow();
  const live = useLive(i18n.language, org.ids);
  const roads = useMapRoads();
  const data = useMemo(() => cutTo(live, org), [live, org]);
  // on a phone fewer units across, so that the names can be read
  const part = useMemo(
    () => ({ view: viewOf(org.around, narrow ? 420 : 1000), own: org.municipality.entity_id, all: new Set(org.ids) }),
    [org, narrow],
  );
  const calm = data.alerts.length + data.expected.length + data.events.length + data.official.length + data.nowAtRisk.length + (data.power?.cuts.length ?? 0) + (data.road?.length ?? 0) === 0;
  if (live.loading) return <Loading />;
  return (
    <>
      {calm && !live.failed && <p className={own.lead}>{t('org.situation.calm')}</p>}
      <div className={css.around}>
        <BoardPicture data={data} line={live.failed || roads.isError ? t('board.incomplete') : null} linked part={part} />
      </div>
      <Attribution credits={live.credits} />
    </>
  );
}
