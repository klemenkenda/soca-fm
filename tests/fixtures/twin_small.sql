-- A small twin for the API tests (plan 08 step 5): 3 sources, 10 entities, 30 series, 2 days of data
-- (2026-01-01 and 2026-01-02, UTC). Everything is invented. Loaded into a fresh schema, so ids start at 1.

INSERT INTO source (name, title, domain, publisher, licence, licence_url, attribution, access_class) VALUES
  ('arso_live', 'ARSO live measurements', 'meteo', 'ARSO', 'CC BY 4.0', 'https://creativecommons.org/licenses/by/4.0/', 'Slovenian Environment Agency (ARSO)', 'public'),
  ('eea_aq',    'EEA air quality',        'aq',    'EEA',  'CC BY 4.0', NULL, 'European Environment Agency', 'public'),
  ('sunseed',   'Smart meters',           'energy', 'Sunseed', NULL, NULL, 'Sunseed', 'internal');

INSERT INTO quantity (code, name_en, name_sl, unit, setting, valid_min, valid_max) VALUES
  ('air_temperature', 'Air temperature', 'Temperatura zraka', 'Cel', 'air', -40, 45),
  ('discharge',       'Discharge',       'Pretok',            'm3/s', 'surface water', 0, 5000),
  ('pm10',            'PM10',            NULL,                'ug/m3', 'air', 0, 2000),
  ('active_power',    'Active power',    'Delovna moč',       'kW', NULL, NULL, NULL);

INSERT INTO entity_type (code, name_en, name_sl, geom_kind, critical) VALUES
  ('station', 'Station', 'Postaja', 'point', false),
  ('municipality', 'Municipality', 'Občina', 'polygon', false),
  ('river', 'River', 'Reka', 'line', false),
  ('meter', 'Smart meter', 'Pametni števec', 'point', false);

-- entities 1..6: stations on a line from south-west to north-east
INSERT INTO entity (type, name, geom, elevation_m)
SELECT 'station', 'Station ' || i, ST_SetSRID(ST_MakePoint(14.0 + 0.1 * i, 46.0 + 0.05 * i), 4326), 300 + 10 * i
FROM generate_series(1, 6) i;
-- 7: a municipality that holds stations 3..6; 8: a river
INSERT INTO entity (type, name, geom) VALUES
  ('municipality', 'Velika Občina', ST_MakeEnvelope(14.25, 46.10, 14.65, 46.35, 4326)),
  ('river', 'Dolga reka', ST_SetSRID(ST_MakeLine(ST_MakePoint(14.0, 46.0), ST_MakePoint(14.7, 46.4)), 4326));
-- 9, 10: smart meters, internal, at deliberately coarse places
INSERT INTO entity (type, name, geom, geom_quality, access_class)
SELECT 'meter', 'Meter ' || i, ST_SetSRID(ST_MakePoint(14.5, 46.05), 4326), 'settlement', 'internal'
FROM generate_series(1, 2) i;

INSERT INTO entity_xref (entity_id, scheme, code) VALUES (1, 'arso_hydro', '1001'), (1, 'arso_meteo', 'A1');

INSERT INTO relation (src_id, dst_id, type, access_class) VALUES
  (1, 2, 'upstream_of', 'public'), (2, 3, 'upstream_of', 'public'), (3, 4, 'upstream_of', 'public'),
  (3, 7, 'located_in', 'public'), (9, 1, 'supplies', 'internal');

-- series 1..6 temperature, 7..12 discharge, 13..18 PM10, 19..24 daily maximum temperature, 25..30 meters
INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class, meta)
SELECT 'arso_live:S' || i || ':t', 1, i, 1, 't', 'Cel', 'instant', '1 hour', 'measured', true, 'public',
       '{"station": "S", "name": "Air temperature at 2 m", "raw": {"operator": "somebody"}}'
FROM generate_series(1, 6) i;
INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class, meta)
SELECT 'arso_live:S' || i || ':q', 1, i, 2, 'q', 'm3/s', 'instant', CASE WHEN i = 1 THEN '1 minute' ELSE '1 hour' END::interval,
       'measured', true, 'public', '{"name": "q"}'  -- a name that only repeats the variable: the API leaves it out
FROM generate_series(1, 6) i;
INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class)
SELECT 'eea_aq:S' || i || ':pm10', 2, i, 3, 'pm10', 'ug/m3', 'mean', '1 hour', 'measured', false, 'public'
FROM generate_series(1, 6) i;
INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, time_label, kind, official, access_class)
SELECT 'eea_aq:S' || i || ':tmax', 2, i, 1, 'tmax', 'Cel', 'max', '1 day', 'local_day', 'measured', false, 'public'
FROM generate_series(1, 6) i;
INSERT INTO series (key, source_id, entity_id, quantity_id, variable, unit, statistic, period, kind, official, access_class, meta)
SELECT 'sunseed:M' || m || ':p' || p, 3, 8 + m, 4, 'p' || p, 'kW', 'mean', '1 hour', 'measured', false, 'internal',
       '{"raw": {"owner": "a person"}}'
FROM generate_series(1, 2) m, generate_series(1, 3) p;

-- values: hourly, the series' number plus half the hour's number; series 7 every minute; 19..24 daily
INSERT INTO obs (series_id, ts, value)
SELECT s.series_id, t.ts, s.series_id + 0.5 * (EXTRACT(epoch FROM t.ts - '2026-01-01T00:00Z'::timestamptz) / 3600)
FROM series s, generate_series('2026-01-01T00:00Z'::timestamptz, '2026-01-02T23:00Z', '1 hour') t(ts)
WHERE s.period = '1 hour';
INSERT INTO obs (series_id, ts, value)
SELECT 7, t.ts, EXTRACT(epoch FROM t.ts - '2026-01-01T00:00Z'::timestamptz) / 60
FROM generate_series('2026-01-01T00:00Z'::timestamptz, '2026-01-02T23:59Z', '1 minute') t(ts);
INSERT INTO obs (series_id, ts, value)
SELECT s.series_id, t.ts, s.series_id
FROM series s, generate_series('2026-01-01T00:00Z'::timestamptz, '2026-01-02T00:00Z', '1 day') t(ts)
WHERE s.period = '1 day';
-- one value that the provider marked as wrong, and the newest value of series 3 likewise
UPDATE obs SET value = 999, flag = 4 WHERE series_id = 1 AND ts = '2026-01-01T05:00Z';
UPDATE obs SET flag = 4 WHERE series_id = 3 AND ts = '2026-01-02T23:00Z';

UPDATE series s SET first_ts = o.first_ts, last_ts = o.last_ts, n_obs = o.n
FROM (SELECT series_id, min(ts) AS first_ts, max(ts) AS last_ts, count(*) AS n FROM obs GROUP BY 1) o
WHERE o.series_id = s.series_id;

INSERT INTO series_latest (series_id, ts, value, flag, prev_ts, prev_value)
SELECT DISTINCT ON (series_id) series_id, ts, value, flag,
       lag(ts) OVER w, lag(value) OVER w
FROM obs WINDOW w AS (PARTITION BY series_id ORDER BY ts)
ORDER BY series_id, ts DESC;

INSERT INTO ingest_file (path, source_id, status, rows_read, rows_loaded) VALUES ('raw/arso_live/tables/x.parquet', 1, 'loaded', 10, 10);

-- an open alert on the temperature of station 2
INSERT INTO rule (code, class, kind, level, selector, params) VALUES ('t_high', 'hazard', 'threshold', 'warning', '{}', '{}');
INSERT INTO alert (rule_id, class, level, series_id, entity_id, subject, opened_at, title)
VALUES (1, 'hazard', 'warning', 2, 2, 'series:2', '2026-01-02T20:00Z', 'High temperature');
