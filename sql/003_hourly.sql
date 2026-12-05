-- Hourly split of Timestral daily quantiles. Run after 001, 002 and a forecast run.
-- Hour quantile = event-free daily quantile x day-type profile share (latest quarter available).
-- On event days at venue stations the extra volume (forecast with events minus without) is spread evenly
-- (or, when the model shows a smaller effect, by the historical uplift of the venue station: venue_event_uplift,
-- measured on real ridership, not invented) over the 2 hours before the event start and the 2 hours after its end; no other number is added.
-- Day types: JOHV weekday term, JOVS weekday school holidays, SAHV/SAVS Saturday, DIJFP Sunday and bank holidays.
-- A station-day without an event-free forecast row uses the with-event row as its base (no extra).
-- A station without a profile falls back to the average share over all stations.

-- Historical event-day uplift per venue station, measured on ridership_daily: entries on an event day divided
-- by the mean of the 5 previous non-event days with the same weekday, minus 1; median over event days, floored at 0.
CREATE OR REPLACE VIEW venue_event_uplift AS
SELECT station_id, median(ratio) AS uplift_ratio, count() AS event_days
FROM (
    SELECT r.station_id AS station_id, r.day AS day, c.event_flag AS event_flag,
           r.entries / avgIf(r.entries, c.event_flag = 0) OVER (
               PARTITION BY r.station_id, toDayOfWeek(r.day) ORDER BY r.day
               ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING) - 1 AS ratio
    FROM ridership_daily AS r
    INNER JOIN covariates_daily AS c ON c.station_id = r.station_id AND c.day = r.day
    WHERE r.station_id IN (SELECT station_id FROM venue_stations)
)
WHERE event_flag = 1 AND isFinite(ratio) AND ratio > 0
GROUP BY station_id;

CREATE OR REPLACE VIEW hourly_forecast AS
WITH
    daily AS (
        SELECT f.*,
            multiIf(c.bank_holiday = 1 OR toDayOfWeek(f.target_day) = 7, 'DIJFP',
                    toDayOfWeek(f.target_day) = 6, if(c.school_holiday = 1, 'SAVS', 'SAHV'),
                    if(c.school_holiday = 1, 'JOVS', 'JOHV')) AS day_type
        FROM forecasts AS f
        LEFT JOIN calendar_daily AS c ON c.day = f.target_day
        WHERE f.source = 'timestral' AND isNull(f.target_hour)
    ),
    with_event AS (SELECT * FROM daily WHERE has(covariates_used, 'event_flag')),
    without_event AS (SELECT * FROM daily WHERE NOT has(covariates_used, 'event_flag')),
    profile AS (
        SELECT station_id, day_type, hour, argMax(share, quarter) AS share
        FROM hourly_profile GROUP BY station_id, day_type, hour
    ),
    -- fallback for a station without a profile: average share over all stations
    avg_profile AS (
        SELECT day_type, hour, avg(share) AS share FROM profile GROUP BY day_type, hour
    ),
    all_events AS (
        SELECT venue, start_ts, end_ts FROM events_history
        UNION ALL SELECT venue, start_ts, end_ts FROM events_upcoming
    ),
    event_hours AS (
        SELECT toUInt32(vs.station_id) AS station_id, toDate(e.start_ts) AS day, h AS hour,
               1 / (2 * 2) AS share_of_extra
        FROM all_events AS e
        INNER JOIN venue_stations AS vs ON vs.venue = e.venue
        ARRAY JOIN arrayConcat(range(greatest(toHour(e.start_ts) - 2, 0), toHour(e.start_ts)),
                               range(toHour(e.end_ts), least(toHour(e.end_ts) + 2, 24))) AS h
    )
SELECT
    w.run_id AS run_id, w.created_at AS created_at, w.model_size AS model_size,
    w.covariates_used AS covariates_used, w.station_id AS station_id, w.target_day AS target_day,
    hr AS hour, w.horizon AS horizon,
    if(p.day_type = '', a.share, p.share) AS share,
    if(n.run_id = '', w.q01, n.q01) AS base_q01,
    if(n.run_id = '', w.q05, n.q05) AS base_q05,
    if(n.run_id = '', w.q10, n.q10) AS base_q10,
    if(n.run_id = '', w.q15, n.q15) AS base_q15,
    if(n.run_id = '', w.q20, n.q20) AS base_q20,
    if(n.run_id = '', w.q25, n.q25) AS base_q25,
    if(n.run_id = '', w.q30, n.q30) AS base_q30,
    if(n.run_id = '', w.q35, n.q35) AS base_q35,
    if(n.run_id = '', w.q40, n.q40) AS base_q40,
    if(n.run_id = '', w.q45, n.q45) AS base_q45,
    if(n.run_id = '', w.q50, n.q50) AS base_q50,
    if(n.run_id = '', w.q55, n.q55) AS base_q55,
    if(n.run_id = '', w.q60, n.q60) AS base_q60,
    if(n.run_id = '', w.q65, n.q65) AS base_q65,
    if(n.run_id = '', w.q70, n.q70) AS base_q70,
    if(n.run_id = '', w.q75, n.q75) AS base_q75,
    if(n.run_id = '', w.q80, n.q80) AS base_q80,
    if(n.run_id = '', w.q85, n.q85) AS base_q85,
    if(n.run_id = '', w.q90, n.q90) AS base_q90,
    if(n.run_id = '', w.q95, n.q95) AS base_q95,
    if(n.run_id = '', w.q99, n.q99) AS base_q99,
    base_q01 * share + x.share_of_extra * greatest(w.q01 - base_q01, ifNull(u.uplift_ratio, 0) * base_q01) AS q01,
    base_q05 * share + x.share_of_extra * greatest(w.q05 - base_q05, ifNull(u.uplift_ratio, 0) * base_q05) AS q05,
    base_q10 * share + x.share_of_extra * greatest(w.q10 - base_q10, ifNull(u.uplift_ratio, 0) * base_q10) AS q10,
    base_q15 * share + x.share_of_extra * greatest(w.q15 - base_q15, ifNull(u.uplift_ratio, 0) * base_q15) AS q15,
    base_q20 * share + x.share_of_extra * greatest(w.q20 - base_q20, ifNull(u.uplift_ratio, 0) * base_q20) AS q20,
    base_q25 * share + x.share_of_extra * greatest(w.q25 - base_q25, ifNull(u.uplift_ratio, 0) * base_q25) AS q25,
    base_q30 * share + x.share_of_extra * greatest(w.q30 - base_q30, ifNull(u.uplift_ratio, 0) * base_q30) AS q30,
    base_q35 * share + x.share_of_extra * greatest(w.q35 - base_q35, ifNull(u.uplift_ratio, 0) * base_q35) AS q35,
    base_q40 * share + x.share_of_extra * greatest(w.q40 - base_q40, ifNull(u.uplift_ratio, 0) * base_q40) AS q40,
    base_q45 * share + x.share_of_extra * greatest(w.q45 - base_q45, ifNull(u.uplift_ratio, 0) * base_q45) AS q45,
    base_q50 * share + x.share_of_extra * greatest(w.q50 - base_q50, ifNull(u.uplift_ratio, 0) * base_q50) AS q50,
    base_q55 * share + x.share_of_extra * greatest(w.q55 - base_q55, ifNull(u.uplift_ratio, 0) * base_q55) AS q55,
    base_q60 * share + x.share_of_extra * greatest(w.q60 - base_q60, ifNull(u.uplift_ratio, 0) * base_q60) AS q60,
    base_q65 * share + x.share_of_extra * greatest(w.q65 - base_q65, ifNull(u.uplift_ratio, 0) * base_q65) AS q65,
    base_q70 * share + x.share_of_extra * greatest(w.q70 - base_q70, ifNull(u.uplift_ratio, 0) * base_q70) AS q70,
    base_q75 * share + x.share_of_extra * greatest(w.q75 - base_q75, ifNull(u.uplift_ratio, 0) * base_q75) AS q75,
    base_q80 * share + x.share_of_extra * greatest(w.q80 - base_q80, ifNull(u.uplift_ratio, 0) * base_q80) AS q80,
    base_q85 * share + x.share_of_extra * greatest(w.q85 - base_q85, ifNull(u.uplift_ratio, 0) * base_q85) AS q85,
    base_q90 * share + x.share_of_extra * greatest(w.q90 - base_q90, ifNull(u.uplift_ratio, 0) * base_q90) AS q90,
    base_q95 * share + x.share_of_extra * greatest(w.q95 - base_q95, ifNull(u.uplift_ratio, 0) * base_q95) AS q95,
    base_q99 * share + x.share_of_extra * greatest(w.q99 - base_q99, ifNull(u.uplift_ratio, 0) * base_q99) AS q99,
    -- normal hour = event-free median x profile share, so ratio_to_normal = entries_hour / normal
    base_q50 * share AS normal_q50,
    if(normal_q50 > 0, q10 / normal_q50, 1) AS ratio_q10,
    if(normal_q50 > 0, q50 / normal_q50, 1) AS ratio_q50,
    if(normal_q50 > 0, q90 / normal_q50, 1) AS ratio_q90
FROM with_event AS w
ARRAY JOIN range(24) AS hr
-- a missing row joins as run_id = '' (no join_use_nulls), so test that instead of IS NULL
LEFT JOIN without_event AS n
    ON n.run_id = w.run_id AND n.station_id = w.station_id AND n.target_day = w.target_day
LEFT JOIN profile AS p ON p.station_id = w.station_id AND p.day_type = w.day_type AND p.hour = hr
LEFT JOIN avg_profile AS a ON a.day_type = w.day_type AND a.hour = hr
LEFT JOIN venue_event_uplift AS u ON u.station_id = w.station_id
LEFT JOIN event_hours AS x ON x.station_id = w.station_id AND x.day = w.target_day AND x.hour = hr;
