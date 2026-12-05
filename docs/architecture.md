# Architecture

## Agents (handoffs are typed JSON, shown in the demo)
| Agent | Model | Does |
|---|---|---|
| Orchestrator | Mistral Large 4 | Receives the trigger or the A→B question, **decides what to forecast** (which stations, which day/hours, model size, which covariates) through a tool call, delegates, makes the final call |
| Context agent | small Mistral | Builds the covariates for the target day: events (venue → stations, start/end, size), weather forecast, bank/school holidays |
| Crowd forecast agent | — (tool) | Calls Timestral per station with those covariates, splits the day into hours, returns quantiles |
| Disruption agent | small Mistral | Reads PRIM traffic info + the incident injected by the judges, redistributes the closed line's load onto nearby lines |
| Itinerary agent | — (tool) | Navitia candidates through PRIM (or hard-coded fallback) |
| Critic | Mistral Large 4 | Rejects calls with too-wide ranges, checks disrupted lines are avoided, applies the "Waze effect" cap |
| Drafter | small Mistral | Writes the traveler answer and the operator proposal |

## What changes the crowd forecast
| Factor | How it enters | Source |
|---|---|---|
| Weather (rain, temperature) | Timestral **known covariates** (daily rain mm, max temp) | Open-Meteo archive + forecast |
| Bank holidays, school holidays | Timestral known covariates (0/1) | calendrier.api.gouv.fr, data.education.gouv.fr (zone C) |
| Day of week | Timestral categorical known covariate | — |
| Events (match, concert, show) | Timestral known covariates per station: `event_flag` (0/1) and `event_size`, only for stations linked to the venue | `events_history` (hand-built) / `events_upcoming` |
| Event hours | The extra volume (forecast with event − without) is placed in the hours before the start and after the end, at the venue's stations; the rest of the day follows the day-type profile | `hourly_profile` + event times |
| Disruptions | **Not a Timestral covariate** (no history). The disrupted line's expected load at each station is redistributed onto other lines at stations within ~600 m (ClickHouse `geoDistance`), pro rata of their normal volume. Only Timestral-forecast volume is moved (no new number is invented) and the reported band switches from q10–q90 to q05–q95 of the Timestral forecast. Presented as a rule-based scenario | PRIM traffic info + injected incident |

Venue → stations (names must match `libelle_arret`, check in ClickHouse):
| Venue | Stations (lines) |
|---|---|
| Parc des Princes | Porte de Saint-Cloud (9), Exelmans (9), Porte d'Auteuil (10) |
| Stade de France | La Plaine–Stade de France (RER B), Stade de France–Saint-Denis (RER D), Saint-Denis–Porte de Paris (13) |
| Accor Arena | Bercy (6, 14), Cour Saint-Émilion (14) |
| Paris La Défense Arena | La Défense (RER A, 1, L, U), Esplanade de La Défense (1) |
| Roland-Garros / Jean-Bouin | Porte d'Auteuil (10), Michel-Ange–Molitor (9, 10) |

## Two sides of the app: traveler and operator
1. **Traveler (no approval needed)**: 3 ranked itineraries with a range, e.g.
   "Take line 6 then RER A: arrival 18:42, crowding up to 1.3× normal (q90). Avoid line 14: concert ending at Bercy,
   crowding up to 2.3× normal (q90)."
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
- `weather_daily(day, rain_mm, temp_max, temp_min, is_forecast)`
- `calendar_daily(day, bank_holiday, school_holiday, day_of_week)`
- `venue_stations(venue, station_id)`
- `disruptions(ts, line, from_station, to_station, source)` — real-time + injected
- `forecasts(run_id, created_at, model_size, station_id, target_day, horizon, q01 … q99, covariates_used)`
- `agent_outputs(run_id, agent, ts, payload JSON)` — includes tool outputs (itineraries, disruptions, context)
- `operator_decisions(run_id, proposal_id, decision, edited_payload, decided_at)`
SQL should do the heavy lifting: aggregation, hourly split via join with profiles, stations near an event with
`geoDistance`, redirected-load sums.

## Evaluation (Langfuse)
- Backtest scores pushed to Langfuse: MAE/MAPE and q10–q90 coverage on unseen event nights,
  **Timestral with all covariates vs without covariates vs seasonal-naive baseline** (same weekday last week), plus an ablation per factor: events, weather, holidays.
- Rule check (0/1): recommended route never uses a disrupted line.
- LLM-as-judge: explanation clear, range shown, trade-off stated.
- Cost per run: declare Mistral Large 4 pricing in Langfuse model definitions, otherwise cost shows 0.
