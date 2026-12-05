-- Every Timestral forecast, live or backtest (rule 2: when it was made and which model size made it).
-- Owner: Derek (forecast_derek/, backtest_derek/). One row per run, station and target day.
CREATE TABLE IF NOT EXISTS forecasts
(
    run_id          String,
    trace_id        String,                               -- Langfuse trace of the run that made the row
    created_at      DateTime64(3, 'UTC'),
    purpose         LowCardinality(String),               -- live | backtest
    model           LowCardinality(String),               -- e.g. mistralai/Timestral-28M
    model_size      LowCardinality(String),               -- e.g. 28M
    covariates_used Array(LowCardinality(String)),        -- e.g. ['day_of_week', 'bank_holiday', 'event_flag']
    station_id      String,                               -- IDFM id_zdc
    station_name    String,
    origin_day      Date,                                 -- last day of history the model saw
    target_day      Date,
    horizon         UInt16,                               -- target_day - origin_day, in days
    normal_entries  Float32,                              -- median of the last 8 same weekdays in the history
    q01 Float32, q05 Float32, q10 Float32, q15 Float32, q20 Float32, q25 Float32, q30 Float32,
    q35 Float32, q40 Float32, q45 Float32, q50 Float32, q55 Float32, q60 Float32, q65 Float32,
    q70 Float32, q75 Float32, q80 Float32, q85 Float32, q90 Float32, q95 Float32, q99 Float32
)
ENGINE = MergeTree
ORDER BY (station_id, target_day, created_at);
