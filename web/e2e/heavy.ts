// Answers as heavy as the live ones (counted on sentinel on 2026-12-21, rounded up), for the budgets:
// the fixture of the paths is too light to say how fast the pages are.
import type { answers } from './api';

const PLACES = 2000;
const STATIONS = 200;
const ALERTS = 40;

/** A ring of `n` points around a place. */
const ring = (lon: number, lat: number, r: number, n: number) =>
  Array.from({ length: n + 1 }, (_, i) => {
    const a = (2 * Math.PI * (i % n)) / n;
    const wobble = 1 + 0.15 * Math.sin(7 * a);
    return [
      Number((lon + r * 1.45 * wobble * Math.cos(a)).toFixed(5)),
      Number((lat + r * wobble * Math.sin(a)).toFixed(5)),
    ];
  });
const polygon = (lon: number, lat: number, r: number, n: number) => ({
  type: 'Polygon',
  coordinates: [ring(lon, lat, r, n)],
});
/** The i-th place of a spread over the country that looks random and is always the same. */
const spot = (i: number) => ({ lon: 13.7 + 2.6 * ((i * 0.618034) % 1), lat: 45.6 + 1.1 * ((i * 0.754878) % 1) });

export function heavy(table: ReturnType<typeof answers>) {
  const now = Date.now();
  const alert = (table['GET /api/v1/alerts']!.body as { items: object[] }).items[0]!;
  const latest = table['GET /api/v1/latest']!.body as { items: object[] };
  return {
    ...table,
    'GET /api/v1/map/base': {
      body: {
        country: polygon(15, 46.15, 0.65, 1500),
        municipalities: Array.from({ length: 212 }, (_, i) => {
          const { lon, lat } = spot(i);
          return { entity_id: 100_000 + i, name: `Municipality ${i}`, geometry: polygon(lon, lat, 0.05, 40) };
        }),
        rivers: Array.from({ length: 21 }, (_, i) => ({
          entity_id: 110_000 + i,
          name: `River ${i}`,
          geometry: { type: 'LineString', coordinates: ring(spot(i).lon, spot(i).lat, 0.2, 126) },
        })),
        bands: Array.from({ length: 9 }, (_, i) => ({
          km: 10 + i * 7.5,
          geometry: polygon(15, 46.15, 0.7 + i * 0.07, 200),
        })),
      },
    },
    'GET /api/v1/map/sites': {
      body: {
        sites: Array.from({ length: PLACES }, (_, i) => ({
          entity_id: i + 1,
          name: `Place ${i}`,
          type: 'monitoring_station',
          ...spot(i),
          n_series: 10,
          last_ts: new Date(now - 3600_000).toISOString(),
          groups: [{ kind: 'measured', source: 'arso_hydro', n: 10 }],
        })),
        unplaced: [],
      },
    },
    'GET /api/v1/latest': {
      body: {
        ...latest,
        items: Array.from({ length: STATIONS }, (_, i) => ({
          ...latest.items[0],
          ...spot(i),
          series_id: i + 10,
          entity_id: i + 1,
          name: `Station ${i}`,
          value: -5 + 12 * ((i * 0.37) % 1),
        })),
      },
    },
    'GET /api/v1/alerts': {
      body: {
        items: Array.from({ length: ALERTS }, (_, i) => ({
          ...alert,
          ...spot(i * 3),
          subject: `series:${1000 + i}`, // of one series only the worst would be shown
          alert_id: i + 1,
          entity_id: i + 1,
        })),
        next: null,
        attribution: [],
      },
    },
  };
}
