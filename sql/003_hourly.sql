-- Hourly split of Timestral daily quantiles. Run after 001, 002 and a forecast run.
-- Hour quantile = event-free daily quantile x day-type profile share (latest quarter available).
-- On event days at venue stations the extra volume (forecast with events minus without) is spread evenly
-- over the 2 hours before the event start and the 2 hours after its end; no other number is added.
-- Day types: JOHV weekday term, JOVS weekday school holidays, SAHV/SAVS Saturday, DIJFP Sunday and bank holidays.
-- A station-day without an event-free forecast row uses the with-event row as its base (no extra).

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
    p.hour AS hour, w.horizon AS horizon,
    ifNull(n.q01, w.q01) * p.share + x.share_of_extra * greatest(w.q01 - ifNull(n.q01, w.q01), 0) AS q01,
    ifNull(n.q05, w.q05) * p.share + x.share_of_extra * greatest(w.q05 - ifNull(n.q05, w.q05), 0) AS q05,
    ifNull(n.q10, w.q10) * p.share + x.share_of_extra * greatest(w.q10 - ifNull(n.q10, w.q10), 0) AS q10,
    ifNull(n.q15, w.q15) * p.share + x.share_of_extra * greatest(w.q15 - ifNull(n.q15, w.q15), 0) AS q15,
    ifNull(n.q20, w.q20) * p.share + x.share_of_extra * greatest(w.q20 - ifNull(n.q20, w.q20), 0) AS q20,
    ifNull(n.q25, w.q25) * p.share + x.share_of_extra * greatest(w.q25 - ifNull(n.q25, w.q25), 0) AS q25,
    ifNull(n.q30, w.q30) * p.share + x.share_of_extra * greatest(w.q30 - ifNull(n.q30, w.q30), 0) AS q30,
    ifNull(n.q35, w.q35) * p.share + x.share_of_extra * greatest(w.q35 - ifNull(n.q35, w.q35), 0) AS q35,
    ifNull(n.q40, w.q40) * p.share + x.share_of_extra * greatest(w.q40 - ifNull(n.q40, w.q40), 0) AS q40,
    ifNull(n.q45, w.q45) * p.share + x.share_of_extra * greatest(w.q45 - ifNull(n.q45, w.q45), 0) AS q45,
    ifNull(n.q50, w.q50) * p.share + x.share_of_extra * greatest(w.q50 - ifNull(n.q50, w.q50), 0) AS q50,
    ifNull(n.q55, w.q55) * p.share + x.share_of_extra * greatest(w.q55 - ifNull(n.q55, w.q55), 0) AS q55,
    ifNull(n.q60, w.q60) * p.share + x.share_of_extra * greatest(w.q60 - ifNull(n.q60, w.q60), 0) AS q60,
    ifNull(n.q65, w.q65) * p.share + x.share_of_extra * greatest(w.q65 - ifNull(n.q65, w.q65), 0) AS q65,
    ifNull(n.q70, w.q70) * p.share + x.share_of_extra * greatest(w.q70 - ifNull(n.q70, w.q70), 0) AS q70,
    ifNull(n.q75, w.q75) * p.share + x.share_of_extra * greatest(w.q75 - ifNull(n.q75, w.q75), 0) AS q75,
    ifNull(n.q80, w.q80) * p.share + x.share_of_extra * greatest(w.q80 - ifNull(n.q80, w.q80), 0) AS q80,
    ifNull(n.q85, w.q85) * p.share + x.share_of_extra * greatest(w.q85 - ifNull(n.q85, w.q85), 0) AS q85,
    ifNull(n.q90, w.q90) * p.share + x.share_of_extra * greatest(w.q90 - ifNull(n.q90, w.q90), 0) AS q90,
    ifNull(n.q95, w.q95) * p.share + x.share_of_extra * greatest(w.q95 - ifNull(n.q95, w.q95), 0) AS q95,
    ifNull(n.q99, w.q99) * p.share + x.share_of_extra * greatest(w.q99 - ifNull(n.q99, w.q99), 0) AS q99,
    -- normal hour = event-free median x profile share, so ratio_to_normal = entries_hour / normal
    ifNull(n.q50, w.q50) * p.share AS normal_q50,
    q10 / normal_q50 AS ratio_q10, q50 / normal_q50 AS ratio_q50, q90 / normal_q50 AS ratio_q90
FROM with_event AS w
LEFT JOIN without_event AS n
    ON n.run_id = w.run_id AND n.station_id = w.station_id AND n.target_day = w.target_day
INNER JOIN profile AS p ON p.station_id = w.station_id AND p.day_type = w.day_type
LEFT JOIN event_hours AS x ON x.station_id = w.station_id AND x.day = w.target_day AND x.hour = p.hour;
