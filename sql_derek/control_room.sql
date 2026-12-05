-- Tables for the control room demo (demo_derek/). Same columns as the team's sql/010_api_tables.sql,
-- so the operator screen and the API read the same rows. Idempotent: nothing is dropped or altered.

CREATE TABLE IF NOT EXISTS agent_outputs
(
    run_id  String,
    agent   LowCardinality(String),
    ts      DateTime64(3) DEFAULT now64(3),
    payload String
)
ENGINE = MergeTree
ORDER BY (run_id, ts);

CREATE TABLE IF NOT EXISTS operator_decisions
(
    run_id         String,
    proposal_id    String,
    decision       LowCardinality(String),
    edited_payload String,
    decided_at     DateTime64(3) DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (decided_at, proposal_id);

CREATE TABLE IF NOT EXISTS sandbox_messages
(
    message_id  String,
    run_id      String,
    proposal_id String,
    kind        LowCardinality(String),
    payload     String,
    status      LowCardinality(String) DEFAULT 'sandbox_only',
    created_at  DateTime64(3) DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (created_at, message_id);
