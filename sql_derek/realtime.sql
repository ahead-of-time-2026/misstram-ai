-- Near-real-time layer for the control room (demo_derek/realtime.py). Idempotent: nothing is dropped or altered.
-- Validations land in validations_live as they happen (in production a stream from the gates every few minutes;
-- in the demo a replay of a real day). A materialized view sums them per station and hour at insert time, so the
-- live check never scans raw rows. hourly_profile_derek holds the IDFM share of a day's entries in each hour.

CREATE TABLE IF NOT EXISTS validations_live
(
    feed       String,
    ts         DateTime('Europe/Paris'),
    station_id String,
    entries    UInt32
)
ENGINE = MergeTree
ORDER BY (feed, station_id, ts);

CREATE TABLE IF NOT EXISTS live_station_hour
(
    feed       String,
    day        Date,
    hour       UInt8,
    station_id String,
    entries    UInt64
)
ENGINE = SummingMergeTree
ORDER BY (feed, station_id, day, hour);

CREATE MATERIALIZED VIEW IF NOT EXISTS live_station_hour_mv TO live_station_hour AS
SELECT feed, toDate(ts) AS day, toHour(ts) AS hour, station_id, sum(entries) AS entries
FROM validations_live
GROUP BY feed, day, hour, station_id;

CREATE TABLE IF NOT EXISTS hourly_profile_derek
(
    station_id String,
    quarter    UInt8,
    day_type   LowCardinality(String),
    hour       UInt8,
    share      Float64
)
ENGINE = ReplacingMergeTree
ORDER BY (station_id, quarter, day_type, hour);
