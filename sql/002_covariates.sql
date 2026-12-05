-- Covariates: weather, calendar, strikes, events, venue stations and the daily view used by Timestral.
-- Tables are created IF NOT EXISTS so this file can run before or after 001_schema.sql.
-- Run order: 001_schema.sql, ingest of `stations` (LOT 01), then this file, then the loaders in sources/.

CREATE TABLE IF NOT EXISTS weather_daily (
    day Date,
    rain_mm Float32,
    temp_max Float32,
    temp_min Float32,
    is_forecast UInt8
) ENGINE = MergeTree ORDER BY day;

CREATE TABLE IF NOT EXISTS calendar_daily (
    day Date,
    bank_holiday UInt8,
    school_holiday UInt8,
    day_of_week UInt8
) ENGINE = MergeTree ORDER BY day;

CREATE TABLE IF NOT EXISTS strike_days (
    day Date,
    scope String,
    description String,
    confidence String,
    source_url String,
    note String
) ENGINE = MergeTree ORDER BY day;

CREATE TABLE IF NOT EXISTS events_history (
    event_id String,
    venue String,
    title String,
    start_ts DateTime,
    end_ts DateTime,
    size Nullable(UInt32),
    station_ids Array(String),
    source_url String
) ENGINE = MergeTree ORDER BY (venue, start_ts);

CREATE TABLE IF NOT EXISTS events_upcoming (
    venue String,
    title String,
    start_ts DateTime,
    end_ts DateTime,
    size Nullable(UInt32),
    station_ids Array(String)
) ENGINE = MergeTree ORDER BY (venue, start_ts);

CREATE TABLE IF NOT EXISTS venue_stations (
    venue String,
    station_id String
) ENGINE = MergeTree ORDER BY (venue, station_id);

-- Venue -> stations, matched on station names (table in docs/architecture.md).
-- Needs `stations(station_id, name, ...)` loaded by LOT 01. Check the match count per venue afterwards.
TRUNCATE TABLE venue_stations;
INSERT INTO venue_stations (venue, station_id)
SELECT DISTINCT v.venue, toString(s.station_id)
FROM stations AS s
INNER JOIN (
    SELECT 'Parc des Princes' AS venue, 'Porte de Saint-Cloud' AS pattern
    UNION ALL SELECT 'Parc des Princes', 'Exelmans'
    UNION ALL SELECT 'Parc des Princes', 'Porte d''Auteuil'
    UNION ALL SELECT 'Stade de France', 'Stade de France'
    UNION ALL SELECT 'Stade de France', 'Porte de Paris'
    UNION ALL SELECT 'Accor Arena', 'Bercy'
    UNION ALL SELECT 'Accor Arena', 'Cour Saint-Emilion'
    UNION ALL SELECT 'Accor Arena', 'Cour Saint-Émilion'
    UNION ALL SELECT 'Paris La Défense Arena', 'La Défense'
    UNION ALL SELECT 'Roland-Garros', 'Porte d''Auteuil'
    UNION ALL SELECT 'Roland-Garros', 'Molitor'
) AS v ON positionCaseInsensitiveUTF8(s.name, v.pattern) > 0;

-- One row per station and day. event_size is the attendance of the biggest event of the day at a linked venue;
-- when the source has no attendance, the median attendance already seen at that venue is used (0 if none).
CREATE OR REPLACE VIEW covariates_daily AS
WITH
    venue_median AS (
        SELECT venue, toUInt32(median(size)) AS typical_size
        FROM events_history
        WHERE size IS NOT NULL
        GROUP BY venue
    ),
    all_events AS (
        SELECT venue, toDate(start_ts) AS day, size FROM events_history
        UNION ALL
        SELECT venue, toDate(start_ts) AS day, size FROM events_upcoming
    ),
    station_events AS (
        SELECT
            vs.station_id AS station_id,
            e.day AS day,
            max(ifNull(e.size, ifNull(m.typical_size, 0))) AS event_size
        FROM all_events AS e
        INNER JOIN venue_stations AS vs ON vs.venue = e.venue
        LEFT JOIN venue_median AS m ON m.venue = e.venue
        GROUP BY vs.station_id, e.day
    )
SELECT
    toString(s.station_id) AS station_id,
    c.day AS day,
    toUInt8(se.station_id != '') AS event_flag,
    ifNull(se.event_size, 0) AS event_size,
    w.rain_mm AS rain_mm,
    w.temp_max AS temp_max,
    c.bank_holiday AS bank_holiday,
    c.school_holiday AS school_holiday,
    toUInt8(sd.day != toDate(0)) AS strike_day,
    c.day_of_week AS day_of_week
FROM stations AS s
CROSS JOIN calendar_daily AS c
LEFT JOIN weather_daily AS w ON w.day = c.day
LEFT JOIN station_events AS se ON se.station_id = toString(s.station_id) AND se.day = c.day
LEFT JOIN (SELECT DISTINCT day FROM strike_days) AS sd ON sd.day = c.day;
