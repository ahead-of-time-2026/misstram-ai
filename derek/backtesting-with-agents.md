# Backtesting with agents — ideas (derek)

Hackathon rule 4: one backtest on a window the model never saw, with the error shown.
Judges may also score a holdout at judging time, so `backtest --start --end` must be
runnable live on any window they pick (see `docs/plan.md`, open questions).

## 1. What we backtests

Two layers, both stored in ClickHouse and scored in Langfuse:

1. **Forecast accuracy** — Timestral quantiles per station vs actual entries.
2. **Agent decision quality** — on historical event nights, did the ranked itinerary
   avoid the crowded/disrupted line? Did the operator proposal match what a human would sign off on?

## 2. Holdout design

- **Time-based split**: train on data `< T`, holdout = event nights after `T`, never seen during fitting.
- **Walk-forward / rolling origin**: for each origin `t`, forecast `t+1..t+H` using only data `<= t`
  (no leakage through known covariates — event flags only up to `t`).
- **Exclude/flag 2020–2021** (Covid) — noted in `docs/data-sources.md`.
- `events_history` (~50 hand-built big events 2024–2025, big venues) drives the backtest;
  the holdout should be recent event nights.
- CLI to build: `python -m src.backtest --start 2025-06-01 --end 2025-12-31` — prints metrics,
  writes to ClickHouse, pushes scores to Langfuse.

## 3. Models compared (every forecast lands in `forecasts` with `created_at` + model size, rule 2)

1. **Seasonal-naive baseline**: same weekday last week.
2. **Timestral-28M without event covariate**.
3. **Timestral-28M with event covariate** (`known_covariates`: event_tonight, school_holiday, bank_holiday).
4. Demo-scenario stations only: **Timestral-209M** (slower, CPU).

This directly answers "with vs without event covariate vs baseline" from `docs/architecture.md`.

## 4. Metrics

- **Point**: MAE and sMAPE per station, aggregated; split event days vs non-event days.
- **Quantile**: pinball loss per quantile; **q10–q90 coverage** (fraction of actuals inside the interval); interval width.
- **Rule check (0/1)**: recommended route never uses a disrupted line.
- **LLM-as-judge** (Langfuse score): explanation clear, range shown, trade-off stated.

## 5. The "with agent" part — agent-in-the-loop backtesting

- **Critic agent** scores every backtest run: weighted error + quantile sanity
  (monotonicity) pushed as Langfuse scores on the run trace, with cost per run.
- **Miss-diagnosis agent**: for the worst ~10 station-days, a small Mistral model explains the
  likely cause (event missing from `events_history`, hourly profile under-estimating the event peak,
  holiday mislabeled). Show this honestly in the demo — "misses included" is in the plan.
- **Decision backtest**: replay the demo scenario (concert at Accor Arena + judges inject
  "line 13 down") on historical event nights; count how often the top-ranked itinerary avoided
  the crowded/disrupted line.
- **"Waze effect" simulation**: cap redirected travelers; simulate the alternative line saturating
  beyond ~N people — presented as simulation only (it is in the "cut" list).
- Each run is an **orchestrator run with typed agent handoffs**, so the backtest trace in Langfuse
  shows data → forecast → critic → (decision) exactly like the live demo.

## 6. Storage & observability

- `forecasts(run_id, created_at, model_size, station_id, target_day, horizon, q01…q99, with_event_covariate)`
- `backtest_scores(run_id, metric, value, station_id, window)` in ClickHouse, mirrored as Langfuse scores.
- `agent_outputs(run_id, agent, ts, payload JSON)` for every agent step of the backtest.

## 7. Pitfalls to state openly in the demo

- Hourly profiles are day-type averages → event-night peaks are under-estimated (documented limitation).
- IDFM validations = entries only, not exits or on-board load.
- Past events are sparse in open data → `events_history` is hand-built and may miss smaller events.
- Vélib has no history → availability is "now" only, never backtested.
