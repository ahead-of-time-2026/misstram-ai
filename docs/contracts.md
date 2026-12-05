# Contracts between folders

Change a contract only through a PR that says so in its title. The front starts on `web/mocks/*.json` that follow
these shapes exactly, then switches to the API.

## API (FastAPI, `api/`)

### `GET /api/stations/crowd?at=2026-12-05T22:45`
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
  "max_redirected": 1500, "risk": "Line 6 saturates above ~1,500 redirected travelers",
  "status": "pending"}]
```
`kind` ∈ `broadcast | extra_trains | staff`. `status` ∈ `pending | approved | edited | rejected`.

### `POST /api/operator/proposals/{proposal_id}/decision`
Request: `{"decision": "approved" | "edited" | "rejected", "edited_details": "optional text"}`
Response: `{"status": "approved", "sandbox_message_id": "uuid"}` — approved actions go to the sandbox only.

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
