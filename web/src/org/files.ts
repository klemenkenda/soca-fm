// Values from files that somebody handed over: told with their date and hour, and never as the state of now.
import './words';

import type { TFunction } from 'i18next';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { formatNumber, formatTime, formatUnit } from '../format';
import { useOrgSensors, type OrgSeries, type OrgStation } from './api';
import { useOrg } from './context';

export const fromFile = (s: OrgSeries) => s.live === false;
/** A place that sends nothing by itself. */
export const onlyFiles = (station: Pick<OrgStation, 'series'>) => station.series.length > 0 && station.series.every(fromFile);

/** What the pointer reads at such a place on a map: its last values, and of when they are. */
export const notesOf = (station: OrgStation, t: TFunction, lang: string): string[] => [
  ...station.series.flatMap((s) => (s.last_value == null ? [] : [`${s.quantity_name ?? ''} ${formatNumber(s.last_value, lang)} ${formatUnit(s.unit)}`.trim()])),
  t('orgLocal.fromFile', { time: formatTime(station.last_ts, lang) }),
];

/** The places whose values are all from files, with their notes. */
export function useFileNotes(): ReadonlyMap<number, string[]> {
  const { t, i18n } = useTranslation();
  const org = useOrg();
  const stations = useOrgSensors(org.slug, org.neighbours.length > 0 ? 'around' : 'own').data?.stations;
  return useMemo(() => new Map((stations ?? []).filter(onlyFiles).map((s) => [s.entity_id, notesOf(s, t, i18n.language)])), [stations, t, i18n.language]);
}
