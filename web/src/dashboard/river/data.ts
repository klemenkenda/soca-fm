// The Krka at Podbočje day by day since 1947, a few kilometres below Kostanjevica na Krki, whose old town is an island (D-157).
// What a level means in the town is told only by newspapers, so it stands here with its sources and is no warning level.
import { useQuery } from '@tanstack/react-query';

import { api, unwrap, type Schemas } from '../../api/client';
import { choice, Days } from '../through/days';

type Raw = Schemas['SeriesDays'];
const KEY = 'arso:hydro:surface:7160:water_level_cm:';
/** The checked means of the days, and where they end the readings: the first that has a day gives its value. */
export const KEYS = [`${KEY}daily`, `${KEY}hourly`, `${KEY}live`] as const;

const PRESS = {
  zurnal: { paper: 'Žurnal24', day: '2014-02-12', url: 'https://www.zurnal24.si/slovenija/cakajo-najhujse-clanek-223232' },
  obzornik: { paper: 'Posavski obzornik', day: '2024-10-03', url: 'https://www.posavskiobzornik.si/novice/krka-v-kostanjeviski-obcini-ze-poplavlja-in-se-narasca-104846' },
  rtv: { paper: 'RTV Slovenija', day: '2014-09-13', url: 'https://www.rtvslo.si/okolje/vzhod-slovenije-pod-vodo-poplave-zahtevale-prvo-zrtev/346245' },
  streets: { paper: 'Žurnal24', day: '2015-10-16', url: 'https://www.zurnal24.si/slovenija/kostanjevica-na-krki-pod-vodo-258307' },
} as const;
/** Levels at Podbočje that newspapers tied to the town, from the lowest to the highest that was named, in cm. No authority has
 * published such levels: these are no thresholds of ARSO, and never to be drawn as those, nor as sharp lines. */
export const REPORTED = [
  { what: 'island', low: 350, high: 360, by: [PRESS.obzornik, PRESS.zurnal] }, // the river reaches the island
  { what: 'exposed', low: 380, high: 380, by: [PRESS.obzornik] }, // the most exposed houses are at risk
  { what: 'half', low: 420, high: 420, by: [PRESS.zurnal] }, // it could flood about half of the houses
] as const;
/** What was seen in the town, on the day of the report: on 13 September 2014 and 3 October 2024 the river was still rising. */
export const SEEN = [
  { what: 'under', by: PRESS.rtv }, // the whole island
  { what: 'streets', by: PRESS.streets },
  { what: 'road', by: PRESS.obzornik }, // the road by the parish house
] as const;
/** What the civil protection writes of the flood of 2010, without the name of the gauge. */
export const OFFICIAL = {
  posavje: 'https://www.gov.si/assets/organi-v-sestavi/URSZR/Izpostava-Brezice/Ocene-ogrozenosti/Ocena-ogrozenosti-zaradi-poplav-v-Posavju.pdf',
} as const;
/** Before this year the same flow stood up to 20 cm lower or higher at the gauge than today: not to be ranked with later ones. */
export const COMPARABLE = 1959;
/** So many days below the level end a flood; fewer are a dip in it. */
const DIP = 3;

export function useRiver() {
  return useQuery({
    queryKey: ['river-days', KEY],
    queryFn: async () => new River(await unwrap(api.GET('/api/v1/series/days', { params: { query: { key: [...KEYS] } } }))),
    staleTime: 600_000,
    refetchInterval: 600_000,
  });
}

export interface Flood {
  from: number;
  to: number;
  /** The highest mean of a day in cm, and the first day that had it. The water stood higher for some hours. */
  top: number;
  on: number;
  /** Days above the level, dips not counted. */
  days: number;
}

export class River extends Days {
  readonly raw: Raw;

  constructor(raw: Raw) {
    const parts = KEYS.map((key) => raw.series.find((s) => s.key === key)?.values ?? []);
    const values = Array.from({ length: Math.max(0, ...parts.map((p) => p.length)) }, (_, i) => parts.find((p) => p[i] != null)?.[i] ?? null);
    while (values.length && values.at(-1) === null) values.pop();
    super(raw.first, values);
    this.raw = raw;
  }
  get entity(): number | null {
    return this.raw.series[0]?.entity_id ?? null;
  }
  /** The series whose forecast and newest reading the page asks for. */
  get live(): number | null {
    return this.raw.series.find((s) => s.key === KEYS[2])?.series_id ?? null;
  }
  comparable(i: number): boolean {
    return this.date(i).getUTCFullYear() >= COMPARABLE;
  }

  /** The times with a mean of the day above a level, the oldest first. A day without a value neither ends one nor counts. */
  floods(level: number): Flood[] {
    const out: Flood[] = [];
    let below = DIP;
    let last = -Infinity;
    this.values.forEach((v, i) => {
      if (v == null) {
        if (i - last > 30) below = DIP; // nothing is known of a whole month: it does not join two floods
        return;
      }
      if (v <= level) return void below++;
      const now = out.at(-1);
      if (now && below < DIP) {
        now.to = i;
        now.days++;
        if (v > now.top) [now.top, now.on] = [v, i];
      } else out.push({ from: i, to: i, top: v, on: i, days: 1 });
      below = 0;
      last = i;
    });
    return out;
  }
  /** The greatest floods of the years that can be compared, the highest first. */
  greatest(level: number, most: number): Flood[] {
    return this.floods(level)
      .filter((f) => this.comparable(f.on))
      .sort((a, b) => b.top - a.top || a.on - b.on)
      .slice(0, most);
  }
  /** Of all days with a value in each month, the share above a level: January first. */
  byMonth(level: number): (number | null)[] {
    const [all, above] = [Array<number>(12).fill(0), Array<number>(12).fill(0)];
    this.values.forEach((v, i) => {
      if (v == null || !this.comparable(i)) return;
      const m = this.date(i).getUTCMonth();
      all[m]!++;
      if (v > level) above[m]!++;
    });
    return all.map((n, m) => (n ? above[m]! / n : null));
  }
  /** On how many days since `COMPARABLE` the water stood at least as high, and when last. */
  asHigh(level: number): { days: number; years: number; last: number | null } {
    const at = this.values.flatMap((v, i) => (v != null && v >= level && this.comparable(i) ? [i] : []));
    return { days: at.length, years: new Set(at.map((i) => this.date(i).getUTCFullYear())).size, last: at.at(-1) ?? null };
  }
}

export const { choose, useChosen, useFollowing } = choice();
