-- Backtest metrics, one row per backtest run, variant, segment and metric (mirrored as Langfuse scores).
-- Owner: Derek (backtest_derek/). The forecasts behind them are in `forecasts` with purpose = 'backtest'
-- and run_id = backtest_id.
CREATE TABLE IF NOT EXISTS backtest_scores
(
    backtest_id  String,
    trace_id     String,                              -- Langfuse trace of the backtest run
    created_at   DateTime64(3, 'UTC'),
    window_start Date,                                -- first held-out day
    window_end   Date,                                -- last held-out day
    horizon_days UInt16,                              -- days forecast from each origin
    model        LowCardinality(String),
    variant      LowCardinality(String),              -- seasonal_naive | timestral | timestral_calendar | ...
    segment      LowCardinality(String),              -- all | event_days | other_days | station:<id_zdc>
    metric       LowCardinality(String),              -- n | mae | wape | coverage | width | skill_vs_naive
    value        Float64
)
ENGINE = MergeTree
ORDER BY (backtest_id, variant, segment, metric);
