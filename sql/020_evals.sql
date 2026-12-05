-- Scenario scores: one row per scenario run. Idempotent.

CREATE TABLE IF NOT EXISTS eval_results
(
    eval_id        String,
    scenario       String,
    side           LowCardinality(String),
    run_id         String,
    trace_id       String,
    scores         Map(String, Float64),
    judge_score    Float64,
    judge_reason   String,
    latency_ms     UInt32,
    cost_eur       Float64,
    judge_cost_eur Float64,
    use_stubs      UInt8,
    created_at     DateTime64(3) DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (created_at, scenario);
