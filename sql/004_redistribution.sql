-- Disruption redistribution: a rule-based SCENARIO, not a Timestral forecast (no open disruption history).
-- Only volume already forecast by Timestral is moved; no number is invented.
--
-- Rules, applied per (day, hour) of the Timestral hourly forecast of one run:
--   1. Closed stations = stations served by the disrupted line, inside the segment between from_station and
--      to_station (bounding box of the two stations; the whole line when from_station = 0).
--   2. The disrupted line's share of a closed station is 1 / (number of lines serving it).
--   3. Same-station transfers first: at an interchange the share stays at that station (entries unchanged).
--   4. A single-line closed station sends its volume to stations of OTHER lines within radius_m (geoDistance),
--      pro rata of the target's normal Timestral median (q50) at that hour. The closed station falls to 0.
--   5. Quantiles are added level by level (q05 + q05 ...). The reported band becomes q05-q95.
-- Idempotent: nothing is dropped. Parameterised views are called like
--   SELECT * FROM redistribution_adjusted(run_id = 'r1', line = '9', from_station = 0, to_station = 0, radius_m = 600)

-- Flows: one row per (source station, destination station, day, hour). moved holds the 21 quantile levels
-- in the order q01 q05 q10 ... q90 q95 q99, same as the forecasts table.
CREATE OR REPLACE VIEW redistribution_flows AS
WITH
    base AS
    (
        SELECT station_id, target_day, target_hour,
               [q01, q05, q10, q15, q20, q25, q30, q35, q40, q45, q50,
                q55, q60, q65, q70, q75, q80, q85, q90, q95, q99] AS q
        FROM forecasts
        WHERE run_id = {run_id:String} AND source = 'timestral' AND target_hour IS NOT NULL
        ORDER BY created_at DESC
        LIMIT 1 BY station_id, target_day, target_hour
    ),
    seg AS
    (
        SELECT station_id, lat, lon, length(lines) AS n_lines
        FROM stations
        WHERE has(lines, {line:String})
          AND ({from_station:UInt32} = 0
               OR (lat BETWEEN (SELECT min(lat) FROM stations WHERE station_id IN ({from_station:UInt32}, {to_station:UInt32})) - 0.002
                           AND (SELECT max(lat) FROM stations WHERE station_id IN ({from_station:UInt32}, {to_station:UInt32})) + 0.002
               AND lon BETWEEN (SELECT min(lon) FROM stations WHERE station_id IN ({from_station:UInt32}, {to_station:UInt32})) - 0.002
                           AND (SELECT max(lon) FROM stations WHERE station_id IN ({from_station:UInt32}, {to_station:UInt32})) + 0.002))
    ),
    closed AS
    (
        SELECT s.station_id AS station_id, s.lat AS lat, s.lon AS lon, s.n_lines AS n_lines,
               b.target_day AS target_day, b.target_hour AS target_hour,
               arrayMap(x -> x / s.n_lines, b.q) AS moved
        FROM seg AS s INNER JOIN base AS b ON b.station_id = s.station_id
    ),
    candidates AS
    (
        SELECT c.station_id AS src, c.target_day AS target_day, c.target_hour AS target_hour, c.moved AS moved,
               t.station_id AS dst, arrayElement(b.q, 11) AS dst_q50
        FROM closed AS c
        INNER JOIN stations AS t ON c.n_lines = 1 AND NOT has(t.lines, {line:String})
             AND geoDistance(c.lon, c.lat, t.lon, t.lat) <= {radius_m:Float64}
        INNER JOIN base AS b ON b.station_id = t.station_id
             AND b.target_day = c.target_day AND b.target_hour = c.target_hour
        WHERE t.station_id NOT IN (SELECT station_id FROM seg)
    ),
    weighted AS
    (
        SELECT src, dst, target_day, target_hour, moved,
               dst_q50 / sum(dst_q50) OVER (PARTITION BY src, target_day, target_hour) AS weight
        FROM candidates
        WHERE dst_q50 > 0
    ),
    nearby AS
    (
        SELECT src, dst, target_day, target_hour, 'nearby' AS kind, weight,
               arrayMap(x -> x * weight, moved) AS moved_share
        FROM weighted
    ),
    same_station AS
    (
        SELECT station_id AS src, station_id AS dst, target_day, target_hour, 'same_station' AS kind,
               toFloat64(1) AS weight, moved
        FROM closed WHERE n_lines > 1
    )
SELECT src, dst, target_day, target_hour, kind, weight, moved_share AS moved FROM nearby
UNION ALL
SELECT src, dst, target_day, target_hour, kind, weight, moved FROM same_station;

-- Adjusted forecasts in the shape of the forecasts table (source = 'disruption').
-- Only changed stations are returned: receiving stations (+ moved volume) and closed single-line stations (0).
-- Interchange stations keep their Timestral numbers (transfers stay on site), so they are not repeated here.
CREATE OR REPLACE VIEW redistribution_adjusted AS
WITH
    base AS
    (
        SELECT station_id, target_day, target_hour, model_size, covariates_used, horizon,
               [q01, q05, q10, q15, q20, q25, q30, q35, q40, q45, q50,
                q55, q60, q65, q70, q75, q80, q85, q90, q95, q99] AS q
        FROM forecasts
        WHERE run_id = {run_id:String} AND source = 'timestral' AND target_hour IS NOT NULL
        ORDER BY created_at DESC
        LIMIT 1 BY station_id, target_day, target_hour
    ),
    flows AS
    (
        SELECT * FROM redistribution_flows(run_id = {run_id:String}, line = {line:String},
               from_station = {from_station:UInt32}, to_station = {to_station:UInt32}, radius_m = {radius_m:Float64})
    ),
    received AS
    (
        SELECT dst AS station_id, target_day, target_hour, sumForEach(moved) AS added
        FROM flows WHERE kind = 'nearby' GROUP BY dst, target_day, target_hour
    ),
    emptied AS
    (
        SELECT DISTINCT src AS station_id, target_day, target_hour
        FROM flows WHERE kind = 'nearby'
    ),
    adjusted AS
    (
        SELECT b.station_id AS station_id, b.target_day AS target_day, b.target_hour AS target_hour,
               b.model_size AS model_size, b.covariates_used AS covariates_used, b.horizon AS horizon,
               arrayMap((x, y) -> x + y, b.q, r.added) AS q
        FROM base AS b INNER JOIN received AS r
             ON r.station_id = b.station_id AND r.target_day = b.target_day AND r.target_hour = b.target_hour
        UNION ALL
        SELECT b.station_id, b.target_day, b.target_hour, b.model_size, b.covariates_used, b.horizon,
               arrayMap(x -> toFloat32(0), b.q) AS q
        FROM base AS b INNER JOIN emptied AS e
             ON e.station_id = b.station_id AND e.target_day = b.target_day AND e.target_hour = b.target_hour
    )
SELECT
    {run_id:String} AS run_id, model_size, covariates_used, 'disruption' AS source,
    station_id, target_day, target_hour, horizon,
    q[1] AS q01, q[2] AS q05, q[3] AS q10, q[4] AS q15, q[5] AS q20, q[6] AS q25, q[7] AS q30,
    q[8] AS q35, q[9] AS q40, q[10] AS q45, q[11] AS q50, q[12] AS q55, q[13] AS q60, q[14] AS q65,
    q[15] AS q70, q[16] AS q75, q[17] AS q80, q[18] AS q85, q[19] AS q90, q[20] AS q95, q[21] AS q99
FROM adjusted;
