# Plan (as of ~13:00, 5 Dec 2026)

## Scope kept
1. Core: Timestral forecasts entries at stations near big venues, with vs without event covariate, vs baseline.
2. Operator screen: drafted actions + range, human approval, sandbox.
3. Traveler screen: 3 A→B itineraries ranked (hard-coded unless the PRIM token arrives in time).
4. Vélib: availability now at origin and destination.

## Cut
Generic routing engine, Vélib forecasting, real "Waze effect" backtest (presented as a simulation, one slide).

## Checkpoints
- **13:30** IDFM ridership 2024–2025 (+ 2026 quarters) in ClickHouse, one Timestral forecast for one station.
  If not reached → fall back to the "silent telecare" idea on the preloaded `electricity_15min` dataset, keeping the agent design.
- **14:30** backtest numbers done, agents traced in Langfuse.
- **15:15** code freeze → video, README, Langfuse access for judges, submit by 15:45.

## Demo scenario
Concert night at Accor Arena (Bercy). Judges inject "line 13 down". Ranking changes live, operator gets a broadcast
proposal and approves it, then we show the Langfuse trace and the backtest table (misses included).

## Open questions / to do now
- [ ] Team registered before 12:30?
- [ ] Ask organizers how the judging holdout works for an open-track project with our own data.
      Prepare `backtest --start --end` runnable live on any window they pick.
- [ ] Ask ClickHouse mentors: is Timestral callable from SQL on the cluster, with covariates?
- [ ] PRIM token (one teammate creates an account) and check `id_zdc` ↔ `stop_area:IDFM:<id>` join.
- [ ] Build `events_history` (~50 events 2024–2025, big venues).
- [ ] Langfuse: project shared with judges, Mistral pricing declared.
- [ ] README section "What we built during the event".

## Suggested split (4–5 people)
| Who | Owns |
|---|---|
| P1 | ClickHouse ingest (IDFM zips + quarters, profiles, Vélib snapshots), SQL views |
| P2 | Timestral wrapper, batch forecasts, backtest vs baseline, scores to Langfuse |
| P3 | Orchestrator + agents, typed handoffs, Langfuse tracing and cost |
| P4 | events_history, events agent, operator/traveler UI (plain), sandbox |
| P5 | Pitch, video, README, PRIM token |
