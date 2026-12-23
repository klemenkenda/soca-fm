// The run of the demonstration (D-165): which minute of the day is shown after so many seconds, and the
// day in the form in which the live board gets the present, so that the board draws both alike.
import type { Schemas } from '../../../api/client';
import type { Alert, EventItem } from '../../../api/queries';

export type DemoDay = Schemas['DemoDay'];

/** The day takes two minutes; its end stands for a while. */
export const DAY_S = 120;
export const END_S = 8;
/** Back to the live board after this, also when somebody has pressed Pause and left. */
export const LIMIT_MS = 10 * 60_000;
export const DAY_MIN = 24 * 60;

/** The hours in which the most happened run slower. */
const slow = (hour: number) => (hour >= 3 && hour < 9 ? 1.8 : 1);
const SHARES = Array.from({ length: 24 }, (_, h) => slow(h));
const WHOLE = SHARES.reduce((a, b) => a + b, 0);

/** Minute of the day after `s` seconds. */
export function minuteAt(s: number): number {
  let left = (Math.max(0, s) / DAY_S) * WHOLE;
  for (let h = 0; h < 24; h++) {
    if (left < SHARES[h]!) return h * 60 + (60 * left) / SHARES[h]!;
    left -= SHARES[h]!;
  }
  return DAY_MIN;
}

/** The other way round. */
export function secondAt(minute: number): number {
  const m = Math.min(DAY_MIN, Math.max(0, minute));
  const h = Math.min(23, Math.floor(m / 60));
  const before = SHARES.slice(0, h).reduce((a, b) => a + b, 0);
  return (DAY_S * (before + (SHARES[h]! * (m - h * 60)) / 60)) / WHOLE;
}

const MINUTE = 60_000;

/** The events as `/events` would have given them, the newest first. */
export function eventsOf(day: DemoDay): EventItem[] {
  const start = Date.parse(day.start);
  const e = day.events;
  return e.minute
    .map((minute, i): EventItem => {
      const at = new Date(start + minute * MINUTE).toISOString();
      return {
        event_id: i + 1, type: day.types[e.type[i]!]!, source: '', ext_id: '', t_start: at, t_end: null, lon: e.lon[i], lat: e.lat[i],
        geom_quality: 'unknown', entity_id: e.entity_id[i], severity: null, magnitude: e.magnitude[i], attrs: {}, first_seen: at, last_seen: at,
      };
    })
    .reverse();
}

/** Those of the 24 hours before `now`, as the board asks for them. */
export function lastDay(events: EventItem[], now: number): EventItem[] {
  return events.filter((e) => {
    const at = Date.parse(e.t_start);
    return at <= now && at > now - DAY_MIN * MINUTE;
  });
}

/** What our model would have warned of by `minute`, as `/forecasts/warnings` gives it. */
export function expectedOf(day: DemoDay, minute: number): Alert[] {
  return day.expected.flatMap((e, i) =>
    e.minute > minute ? [] : [{
      alert_id: 1000 + i, class: 'hazard', level: 'warning', state: 'open', kind: 'forecast_exceedance', rule: 'river_expected', label: '', title: e.place,
      subject: `entity:${e.entity_id}`, entity_id: e.entity_id, place: e.place, lon: e.lon, lat: e.lat, quantity: e.quantity, unit: e.unit,
      opened_at: day.start, threshold: e.threshold, evidence: {},
      expected: { from: `${e.expected_day}T12:00:00Z`, peak: e.median, peak_ts: `${e.expected_day}T12:00:00Z`, probability: e.probability, issued: day.start, model: 'river_mix', group: 'rivers' },
    }],
  );
}

/** The gauges above a level, as `/alerts` gives an alert. They stand all day: the hour is not known. */
export function alertsOf(day: DemoDay): Alert[] {
  return day.gauges.map((g, i) => ({
    alert_id: i + 1, class: 'hazard', level: g.level, state: 'open', kind: 'threshold', rule: `high_water_${g.passed}`, label: '', title: g.place,
    subject: `entity:${g.entity_id}`, entity_id: g.entity_id, place: g.place, lon: g.lon, lat: g.lat, quantity: g.quantity, unit: g.unit,
    opened_at: day.start, last_value: g.value, threshold: g.threshold, evidence: {},
  }));
}
