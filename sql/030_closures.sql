-- Past planned closures (hand-built, sourced list in data/closures_history.csv) and their measured impact.
-- Used to check the rule-based redistribution of sql/004 against real history. Daily entries only.
CREATE TABLE IF NOT EXISTS closures_history
(
    closure_id String,
    line LowCardinality(String),
    from_station String,
    to_station String,
    start_date Date,
    end_date Date,
    kind LowCardinality(String),
    source_url String,
    closed_station_ids Array(UInt32),
    confidence String
)
ENGINE = ReplacingMergeTree
ORDER BY closure_id;

-- One row per (closure, station). role: 'closed_single' (served only by the closed line),
-- 'transfer' (closed line + other lines), 'neighbor' (other lines, within 2 km of a closed station),
-- 'control' (every station farther than 2 km: catches holiday/seasonal swings for a difference-in-differences).
-- expected = mean entries on the same weekday in the 4 weeks before and after the closure
-- (bank holidays and strike days removed from both windows), summed over the clean closure days.
CREATE OR REPLACE VIEW closure_station_impact AS
WITH
    clean_days AS
    (
        SELECT day, toDayOfWeek(day) AS dow FROM calendar_daily FINAL WHERE bank_holiday = 0 AND strike = 0
    ),
    closed AS
    (
        SELECT c.closure_id AS closure_id, s.station_id AS station_id, s.lat AS lat, s.lon AS lon,
               if(length(s.lines) = 1, 'closed_single', 'transfer') AS role
        FROM (SELECT * FROM closures_history FINAL) AS c
        INNER JOIN stations AS s ON has(c.closed_station_ids, s.station_id)
    ),
    near AS
    (
        SELECT c.closure_id AS closure_id, t.station_id AS station_id,
               min(geoDistance(c.lon, c.lat, t.lon, t.lat)) AS distance_m
        FROM closed AS c
        CROSS JOIN stations AS t
        GROUP BY closure_id, station_id
    ),
    roles AS
    (
        SELECT closure_id, station_id, role, toFloat64(0) AS distance_m FROM closed
        UNION ALL
        SELECT n.closure_id AS closure_id, n.station_id AS station_id, if(n.distance_m <= 2000, 'neighbor', 'control') AS role, n.distance_m AS distance_m
        FROM near AS n
        LEFT ANTI JOIN closed AS c ON c.closure_id = n.closure_id AND c.station_id = n.station_id
    ),
    windows AS
    (
        SELECT c.closure_id AS closure_id, d.day AS day, d.dow AS dow,
               toUInt8(d.day BETWEEN c.start_date AND c.end_date) AS in_closure
        FROM (SELECT * FROM closures_history FINAL) AS c
        CROSS JOIN clean_days AS d
        WHERE d.day BETWEEN c.start_date - 28 AND c.end_date + 28
    ),
    daily AS
    (
        SELECT r.closure_id AS closure_id, r.station_id AS station_id, r.role AS role, r.distance_m AS distance_m,
               w.dow AS dow, w.in_closure AS in_closure, sum(rd.entries) AS entries, count() AS n_days
        FROM roles AS r
        INNER JOIN windows AS w ON w.closure_id = r.closure_id
        INNER JOIN ridership_daily AS rd ON rd.station_id = r.station_id AND rd.day = w.day
        GROUP BY closure_id, station_id, role, distance_m, dow, in_closure
    ),
    by_dow AS
    (
        SELECT closure_id, station_id, role, distance_m, dow,
               sumIf(entries, in_closure = 1) AS observed,
               sumIf(n_days, in_closure = 1) AS closure_days,
               sumIf(entries, in_closure = 0) / nullIf(sumIf(n_days, in_closure = 0), 0) AS base_mean
        FROM daily
        GROUP BY closure_id, station_id, role, distance_m, dow
    )
SELECT closure_id, station_id, role, distance_m,
       sum(observed) AS observed,
       sum(base_mean * closure_days) AS expected
FROM by_dow
WHERE closure_days > 0 AND base_mean IS NOT NULL
GROUP BY closure_id, station_id, role, distance_m;
