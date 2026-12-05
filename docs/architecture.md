# Architecture

## Agents (handoffs are typed JSON, shown in the demo)
| Agent | Model | Does |
|---|---|---|
| Orchestrator | Mistral Large 4 | Receives the trigger or the A→B question, plans, delegates, makes the final call |
| Events agent | small Mistral | Reads upcoming events, turns them into covariates (venue, end time, size, nearest stations) |
| Crowd forecast agent | — (tool) | Calls Timestral per station for the time the traveler will be there; returns quantiles |
| Disruption agent | small Mistral | Reads PRIM traffic info + the incident injected by the judges |
| Itinerary agent | — (tool) | Navitia candidates (or hard-coded fallback), plus Vélib availability now |
| Critic | Mistral Large 4 | Rejects calls with too-wide ranges, checks disrupted lines are avoided, applies the "Waze effect" cap |
| Drafter | small Mistral | Writes the traveler answer and the operator proposal |

## Two outputs
1. **Traveler (no approval needed)**: 3 ranked itineraries with a range, e.g.
   "Take line 6 then RER A: arrival 18:42 (q90 18:51). Avoid line 14: concert ending at Bercy, crowding q90 2.3× normal."
   If the range is too wide the agent says so and asks: fastest or safest?
2. **Operator (human approval required, rule 5)**: draft actions with forecast, range, reasoning, risk:
   - broadcast "For the concert exit, take line 6 at Bercy" on 3 stations' screens + app, 22:30–23:30
   - request extra trains on line 14, 22:45–23:15
   - station staff to redirect flows
   - cap on redirected travelers (beyond ~N the alternative line saturates — "Waze effect", simulation only)
   Operator clicks Approve / Edit / Reject → stored in ClickHouse, traced in Langfuse, sent to a sandbox only.

## ClickHouse tables (suggested)
- `ridership_daily(station_id, station_name, day, entries)` — from IDFM, summed over ticket types
- `hourly_profile(station_id, quarter, day_type, hour, share)`
- `events_history(event_id, venue, start_ts, end_ts, size, station_ids)` — hand-built for backtest
- `events_upcoming(...)` — from Que faire à Paris
- `velib_snapshots(ts, station_id, bikes, docks)`
- `forecasts(run_id, created_at, model_size, station_id, target_day, horizon, q01 … q99, with_event_covariate)`
- `agent_outputs(run_id, agent, ts, payload JSON)`
- `operator_decisions(run_id, proposal_id, decision, edited_payload, decided_at)`
SQL should do the heavy lifting: aggregation, hourly split via join with profiles, stations near an event with
`geoDistance`, redirected-load sums.

## Evaluation (Langfuse)
- Backtest scores pushed to Langfuse: MAE/MAPE and q10–q90 coverage on unseen event nights,
  **Timestral with vs without event covariate vs seasonal-naive baseline** (same weekday last week).
- Rule check (0/1): recommended route never uses a disrupted line.
- LLM-as-judge: explanation clear, range shown, trade-off stated.
- Cost per run: declare Mistral Large 4 pricing in Langfuse model definitions, otherwise cost shows 0.
