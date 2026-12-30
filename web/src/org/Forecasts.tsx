// The forecasts for places in the municipality and beside it: the groups that have any there, each with its model, how
// good it is, and its curves with the band. A model on trial comes as a group of its own, once it is good enough.
import { useQueries } from '@tanstack/react-query';
import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router';

import { forecastSeriesQuery, useForecastGroups, type ForecastGroup, type ForecastSeriesItem } from '../api/queries';
import status from '../components/status/status.module.css';
import { Answer, Failed, Loading } from '../components/states';
import { GroupFacts, GroupSeries } from '../pages/ForecastsPage';
import { areaAt, useOrg } from './context';
import css from './org.module.css';

export function OrgForecasts() {
  const { t } = useTranslation();
  const groups = useForecastGroups();
  return (
    <>
      <p className={css.lead}>{t('org.forecasts.lead')}</p>
      <Answer query={groups} isEmpty={(d) => d.items.length === 0}>
        {(d) => <Groups groups={d.items} />}
      </Answer>
    </>
  );
}

function Groups({ groups }: { groups: ForecastGroup[] }) {
  const { t } = useTranslation();
  const org = useOrg();
  const [params, setParams] = useSearchParams();
  const lists = useQueries({ queries: groups.map((g) => forecastSeriesQuery(g.id)) });
  const here = useCallback((s: ForecastSeriesItem) => areaAt(org, s) !== null, [org]);
  const found = groups.filter((_, i) => lists[i]!.data?.items.some(here));
  const group = found.find((g) => g.id === params.get('group')) ?? found[0];
  if (!group) {
    if (lists.some((l) => l.isPending)) return <Loading />;
    if (lists.some((l) => l.isError)) return <Failed onRetry={() => lists.forEach((l) => l.isError && void l.refetch())} />;
    return <p className={css.quiet}>{t('org.forecasts.none')}</p>;
  }
  return (
    <>
      <div className={status.choice} role="group" aria-label={t('forecasts.groups')}>
        {found.map((g) => (
          <button key={g.id} type="button" aria-pressed={g.id === group.id} onClick={() => setParams({ group: g.id }, { replace: true })}>
            {t(`forecasts.group.${g.id}`, { defaultValue: g.title })}
          </button>
        ))}
      </div>
      <GroupSeries key={group.id} group={group.id} daily={group.step_s >= 86400} keep={here} />
      <h2 className={css.about}>{t('org.forecasts.about')}</h2>
      <p className={css.quiet}>{t('org.forecasts.everywhere')}</p>
      <GroupFacts group={group} />
    </>
  ); // prettier-ignore
}
