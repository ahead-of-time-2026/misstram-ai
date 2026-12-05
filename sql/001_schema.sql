-- MissTram ClickHouse schema: the single source for every table.
-- Run with: uv run python -m ingest.run schema   (statements are split on semicolons).
-- Other lots must ask before changing a table.
--
-- Station key: station_id = IDFM "zone de correspondance" id (id_zdc, also named
-- ida / lda / ID_REFA_LDA / ID_ZDC in the ridership files, id_ref_zdc in the station
-- location dataset). Several line stops (code_stif_arret) of one interchange share it.

-- Raw ridership rows exactly as published (one row per day, stop and ticket category).
-- nb_vald stays a string because small counts are masked or formatted ("1 020").
CREATE TABLE IF NOT EXISTS ridership_raw
(
    day Date,
    station_id UInt32,
    station_name String,
    code_stif_res LowCardinality(String),
    code_stif_arret String,
    categorie_titre LowCardinality(String),
    nb_vald String,
    source_file LowCardinality(String)
)
ENGINE = MergeTree
ORDER BY (source_file, day, station_id);

-- Daily entries per station, summed over ticket categories (filled by SQL from ridership_raw).
-- masked_rows counts raw rows whose value was masked/unreadable (counted as 0 entries).
CREATE TABLE IF NOT EXISTS ridership_daily
(
    station_id UInt32,
    station_name String,
    day Date,
    entries UInt64,
    masked_rows UInt16
)
ENGINE = MergeTree
ORDER BY (station_id, day);

-- Share of a day's entries per hour, per day type. share is a fraction (0..1).
-- quarter looks like '2025Q3'. day_type: JOHV weekday term, JOVS weekday holidays,
-- SAHV Saturday, SAVS Saturday holidays, DIJFP Sunday and bank holidays.
CREATE TABLE IF NOT EXISTS hourly_profile
(
    station_id UInt32,
    quarter LowCardinality(String),
    day_type LowCardinality(String),
    hour UInt8,
    share Float32
)
ENGINE = MergeTree
ORDER BY (station_id, quarter, day_type, hour);

CREATE TABLE IF NOT EXISTS stations
(
    station_id UInt32,
    name String,
    lat Float64,
    lon Float64,
    lines Array(String)
)
ENGINE = MergeTree
ORDER BY station_id;

-- Hand-built list of big events for the backtest (docs/data-sources.md).
CREATE TABLE IF NOT EXISTS events_history
(
    event_id String,
    venue LowCardinality(String),
    title String,
    start_ts DateTime,
    end_ts DateTime,
    size UInt32,
    station_ids Array(UInt32),
    source String
)
ENGINE = MergeTree
ORDER BY (venue, start_ts);

CREATE TABLE IF NOT EXISTS events_upcoming
(
    event_id String,
    venue LowCardinality(String),
    title String,
    start_ts DateTime,
    end_ts DateTime,
    size UInt32,
    station_ids Array(UInt32),
    source String,
    fetched_at DateTime DEFAULT now()
)
ENGINE = MergeTree
ORDER BY (venue, start_ts);

CREATE TABLE IF NOT EXISTS weather_daily
(
    day Date,
    rain_mm Float32,
    temp_max Float32,
    temp_min Float32,
    is_forecast UInt8
)
ENGINE = ReplacingMergeTree
ORDER BY day;

CREATE TABLE IF NOT EXISTS calendar_daily
(
    day Date,
    bank_holiday UInt8,
    school_holiday UInt8,
    day_of_week UInt8,
    strike UInt8 DEFAULT 0
)
ENGINE = ReplacingMergeTree
ORDER BY day;

CREATE TABLE IF NOT EXISTS venue_stations
(
    venue LowCardinality(String),
    station_id UInt32
)
ENGINE = MergeTree
ORDER BY (venue, station_id);

-- Real-time and injected disruptions (no open history).
CREATE TABLE IF NOT EXISTS disruptions
(
    ts DateTime,
    line String,
    from_station UInt32,
    to_station UInt32,
    source LowCardinality(String)
)
ENGINE = MergeTree
ORDER BY (ts, line);

-- Every Timestral forecast (and disruption-redistributed scenario). q01 ... q99 are the
-- 21 Timestral quantile levels (0.01, 0.05, 0.10 ... 0.90, 0.95, 0.99).
-- target_hour is NULL for a daily forecast. Values are entries (validations).
CREATE TABLE IF NOT EXISTS forecasts
(
    run_id String,
    created_at DateTime64(3) DEFAULT now64(3),
    model_size LowCardinality(String),
    covariates_used Array(String),
    source Enum8('timestral' = 1, 'disruption' = 2),
    station_id UInt32,
    target_day Date,
    target_hour Nullable(UInt8),
    horizon UInt16,
    q01 Float32,
    q05 Float32,
    q10 Float32,
    q15 Float32,
    q20 Float32,
    q25 Float32,
    q30 Float32,
    q35 Float32,
    q40 Float32,
    q45 Float32,
    q50 Float32,
    q55 Float32,
    q60 Float32,
    q65 Float32,
    q70 Float32,
    q75 Float32,
    q80 Float32,
    q85 Float32,
    q90 Float32,
    q95 Float32,
    q99 Float32
)
ENGINE = MergeTree
ORDER BY (run_id, station_id, target_day, created_at);

CREATE TABLE IF NOT EXISTS agent_outputs
(
    run_id String,
    agent LowCardinality(String),
    ts DateTime64(3) DEFAULT now64(3),
    payload String  -- JSON text, read with JSONExtract functions
)
ENGINE = MergeTree
ORDER BY (run_id, ts);

CREATE TABLE IF NOT EXISTS operator_decisions
(
    run_id String,
    proposal_id String,
    decision Enum8('approved' = 1, 'edited' = 2, 'rejected' = 3),
    edited_payload String,
    decided_at DateTime64(3) DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (run_id, proposal_id, decided_at);

-- Nothing is sent for real: approved actions land here (sandbox only).
CREATE TABLE IF NOT EXISTS sandbox_messages
(
    run_id String,
    proposal_id String,
    channel LowCardinality(String),
    payload String,
    sent_at DateTime64(3) DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (run_id, proposal_id, sent_at);

-- Backtest and evaluation results (MAE, MAPE, coverage, baselines, ablations).
CREATE TABLE IF NOT EXISTS backtest_results
(
    run_id String,
    created_at DateTime64(3) DEFAULT now64(3),
    variant LowCardinality(String),
    station_id UInt32,
    target_day Date,
    actual Float32,
    q10 Float32,
    q50 Float32,
    q90 Float32,
    baseline_naive Float32
)
ENGINE = MergeTree
ORDER BY (run_id, variant, station_id, target_day);

-- Metrics per backtest run and variant (created by the backtest lot, kept here as the schema source).
CREATE TABLE IF NOT EXISTS backtest_metrics
(
    run_id String,
    created_at DateTime64(3) DEFAULT now64(3),
    model_size LowCardinality(String),
    start_day Date,
    end_day Date,
    variant LowCardinality(String),
    subset LowCardinality(String),
    n UInt32,
    mae Float64,
    mape Float64,
    wape Float64,
    cov80 Float64,
    cov90 Float64,
    pinball Float64
)
ENGINE = MergeTree
ORDER BY (run_id, variant, subset);
