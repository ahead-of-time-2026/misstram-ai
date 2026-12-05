# Contracts between folders

Change a contract only through a PR that says so in its title. The front starts on `web/mocks/*.json` that follow
these shapes exactly, then switches to the API.

## API (FastAPI, `api/`)

### `GET /api/stations/crowd?at=2026-12-05T22:45`
With `USE_STUBS=false`: hourly Timestral quantiles (`hourly_forecast`) of the forecast run of that day that covers the
most stations; `[]` when no run exists for the day. `at` without a timezone is Paris time.
```json
[{"station_id": "71135", "name": "Bercy", "lat": 48.8402, "lon": 2.3794,
  "ratio_to_normal": {"q10": 1.4, "q50": 1.9, "q90": 2.3},
  "entries_hour": {"q10": 3100, "q50": 4200, "q90": 5100},
  "drivers": ["Concert ending at Accor Arena at 22:45", "Rain 6 mm", "Line 13 disruption: +18% redistributed"]}]
```

### `POST /api/route`
Request: `{"from": {"lat": 48.84, "lon": 2.38}, "to": {"lat": 48.87, "lon": 2.30}, "depart_at": "2026-12-05T22:50"}`
```json
{"run_id": "uuid",
 "itineraries": [{
   "rank": 1, "summary": "Line 6 then RER A",
   "arrival_scheduled": "23:21",
   "crowd_score": {"q50": 1.3, "q90": 1.6},
   "legs": [{"mode": "metro", "line": "6", "from": "Bercy", "to": "Nation", "crowd_ratio_q90": 1.3}],
   "explanation": "Avoid line 14: concert exit at Bercy, crowding q90 2.3x normal."}],
 "uncertain": false,
 "question": null}
```
`arrival_scheduled` comes from the journey planner (Navitia); every crowd number comes from Timestral quantiles
(`crowd_ratio_q90`, `crowd_score` = worst leg ratio). Itineraries are ranked by scheduled arrival, then crowd q90.
If `uncertain` is true, `question` holds what the agent asks the traveler (e.g. "Fastest or safest?").

### `GET /api/operator/proposals`
```json
[{"proposal_id": "uuid", "run_id": "uuid", "kind": "broadcast",
  "title": "Advise line 6 for the concert exit at Bercy",
  "details": "Screens at Bercy, Gare de Lyon, Cour Saint-Émilion + app, 22:30–23:30",
  "forecast": {"station": "Bercy", "ratio_q50": 1.9, "ratio_q90": 2.3},
  "options": [
    {"cover": "q90", "action": "2 extra trains on line 9, 22:30-23:30", "expected_entries": 5100},
    {"cover": "q50", "action": "1 extra train on line 9, 22:45-23:15", "expected_entries": 4200}],
  "recommended": "q90",
  "max_redirected": 1500, "risk": "Line 6 saturates above ~1,500 redirected travelers",
  "status": "pending"}]
```
`kind` ∈ `broadcast | extra_trains | staff`. `status` ∈ `pending | approved | edited | rejected`.
An operator run never returns an empty list: when no station needs action it returns one `staff` proposal titled
"No action needed: keep monitoring" (busiest forecast station, both options keep the usual service).

### `POST /api/operator/proposals/{proposal_id}/decision`
Request: `{"decision": "approved" | "edited" | "rejected", "edited_details": "optional text"}`
Response: `{"status": "approved", "sandbox_message_id": "uuid"}` — approved actions go to the sandbox only.

Every operator proposal gives the action sized to cover the q90 **and** the action at the median, like the
organizers' example ("order 420 units to cover the q90, or 310 at the median").

### `GET /api/runs/{run_id}`
```json
{"run_id": "uuid", "trigger": "Line 9 disrupted (injected)",
 "plan": [{"step": 1, "agent": "context", "goal": "Events, weather, calendar for tonight"}],
 "steps": [{"agent": "forecast", "tool": "forecast_station_days", "args": {"stations": ["..."], "model": "Timestral-209M"},
            "sql": "SELECT ... FROM covariates_daily ...", "timestral_call": "SELECT ... / forecaster.forecast(...)",
            "duration_ms": 840}],
 "cost_usd": 0.012, "latency_ms": 6400, "langfuse_trace_url": "https://..."}
```

### `POST /api/demo/incident`
Injects a disruption (`source=injected`) into `disruptions` (`ts` stored in UTC). Request (all optional, default
the demo segment of line 9): `{"line": "9", "from_station": "Michel-Ange - Molitor", "to_station": "Porte de Saint-Cloud"}`.
The `Disruption` model also carries optional `end_ts` and `severity` (live PRIM messages fill them).
Response: `{"line": "9", "from_station": "Exelmans", "to_station": "Porte de Saint-Cloud", "source": "injected", "start_ts": "2026-12-05T22:40:00"}`

### `POST /api/operator/trigger`
Runs `agents.run_operator` on a time window. Request: `{"start": "2026-12-05T22:00", "end": "2026-12-05T23:30", "reason": "optional"}`
(passed to the agent as that dict). Response: a list of proposals, same shape as `GET /api/operator/proposals`; they also
appear in that list afterwards.

`GET /api/runs/{run_id}` reads the run summary from `agent_outputs` (`agent = 'run_summary'`, payload = the `RunSummary` JSON).
With `USE_STUBS=true` an unknown id returns the mock run.

## Forecast module (`forecast/`) → used by agents
```python
def forecast_station_days(station_ids: list[str], start: date, horizon_days: int,
                          with_events: bool = True, model: str = "mistralai/Timestral-28M") -> str:
    """Runs Timestral, writes rows to ClickHouse `forecasts`, returns the run_id."""
```

## Sources (`sources/`) → used by agents
```python
def upcoming_events(day: date) -> list[dict]          # venue, end_ts, size, station_ids
def candidate_itineraries(origin, destination, depart_at) -> list[dict]  # 3 candidates, legs with station_ids
def weather(day: date) -> dict                       # rain_mm, temp_max (history or forecast)
def calendar(day: date) -> dict                      # bank_holiday, school_holiday, day_of_week
def active_disruptions(at: datetime) -> list[dict]   # line, from/to station, source (prim | injected)
```

## ClickHouse tables
See `docs/architecture.md`. Owners create tables through SQL files in `sql/` (Greg reviews schema changes).

## GET /api/backtest
Latest stored Timestral-209M backtest, all station-days, read from `backtest_metrics`:
`{model, start, end, n, wape, naive_wape, coverage_q10_q90}` (percentages). Empty object if ClickHouse is unreachable.
