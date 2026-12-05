# Forecast and backtest

Timestral forecasts of how many people will enter each Paris metro and RER station on a given day, with a range
around every number. Forecasts are stored in ClickHouse and traced in Langfuse, and a backtest measures them on days
the model never saw.

**Owner:** Derek · **Folders:** `forecast_derek/`, `backtest_derek/`, `sql_derek/forecasts.sql`, `sql_derek/backtest_scores.sql` ·
**Deliverables:** D4 (forecasts stored) and D5 (backtest) in [`docs/team.md`](../docs/team.md)

Every folder of this part ends in `_derek`, so the branch merges into the shared repository without touching anyone
else's folders. Agents import `forecast_derek` (`docs/contracts.md` still calls the module `forecast/`).

## In one minute

- **The question it answers.** "How many people will enter Bercy station on Saturday, and how sure are we?" The answer
  is a median and a range (21 quantiles, q01 to q99) for every station and day.
- **Who uses it.** The Mistral Large 4 orchestrator in `agents/` decides which stations and days to forecast, then calls
  `forecast_station_days()`. The API in `api/` reads the stored rows to show crowding with its range.
- **Every number comes from Timestral.** It runs zero-shot on a CPU, with covariates known in advance (day of week,
  holidays, events). Each row records the model size and when it was made.
- **The proof.** `python -m backtest_derek --start … --end …` replays any past window and compares Timestral with a
  seasonal-naive baseline. The errors are stored in ClickHouse and attached as scores to the Langfuse trace.
- **The result.** January–June 2026, 11 stations next to big venues, 1,983 station-days: Timestral's error is 10.4%
  against 13.7% for the baseline (24% lower), and 83% of real values fall inside its q10–q90 band (80% expected).

## Design

### Where it fits in MissTram

```mermaid
flowchart LR
    subgraph pipe["forecast_derek/ pipeline"]
        direction LR
        data["1 · history<br/>data.py"] --> cov["2 · covariates<br/>covariates.py"] --> ts["3 · Timestral<br/>model.py"] --> out["4 · rows<br/>run.py"]
    end

    orch["agents/<br/>Mistral Large 4 orchestrator"] -->|"forecast_station_days()"| pipe
    bt["backtest_derek/<br/>python -m backtest_derek"] -->|"replays past windows"| pipe
    src[("ClickHouse<br/>ridership_daily · calendar_daily · events")] --> data
    src --> cov
    idfm["IDFM open-data API<br/>fallback"] -.-> data
    out --> fc[("ClickHouse<br/>forecasts")]
    bt --> bs[("ClickHouse<br/>backtest_scores")]
    fc --> api["api/ and web/<br/>crowd map · routes · operator actions"]
    pipe -.->|"spans"| lf["Langfuse<br/>traces and scores"]
    bt -.->|"scores"| lf
```

### One forecast call

```mermaid
sequenceDiagram
    participant A as Orchestrator (agents/)
    participant F as forecast_derek/
    participant C as ClickHouse
    participant T as Timestral (CPU)
    participant L as Langfuse
    A->>F: forecast_station_days(["71607", "71576"], 2026-12-05, 1)
    F->>C: daily entries, calendar, events
    C-->>F: history (days × stations)
    F->>T: predict(history, horizon, covariates)
    T-->>F: 21 quantiles per station and day
    F->>C: INSERT INTO forecasts
    F-->>A: run_id
    F--)L: spans for each query, the Timestral call and the insert
```

Step by step:

1. **Load the history** (`data.py`). Daily entries per station come from ClickHouse `ridership_daily`. Until that table
   is loaded, they come from the IDFM open-data API (July 2025 to June 2026), cached in `data/`. Days before 2022 are
   left out (Covid years).
2. **Build the covariates** (`covariates.py`). These are values known in advance, over the history *and* the forecast
   days: day of week (categorical), bank holidays (computed), school holidays (`calendar_daily`) and an event flag per
   station (`events_history` / `events_upcoming`). A covariate is used only when its table exists, and each row
   records which ones were used.
3. **Forecast** (`model.py`). Timestral forecasts all stations in one batch and returns 21 quantile levels per station
   and day. If the data stops before the requested day (IDFM publishes with a delay), the gap is forecast too and
   dropped from the result.
4. **Add a reference** (`run.py`). `normal_entries` is the median of the last 8 same weekdays, so the API can say
   "1.9× a normal Saturday".
5. **Store** (`run.py`, `db.py`). One row per station and day goes into ClickHouse `forecasts`, with `run_id`,
   `created_at`, model, model size, covariates and the Langfuse `trace_id`.
6. **Trace**. Each run is one Langfuse trace, and every ClickHouse query, IDFM call and Timestral call is a span inside
   it. Called from an agent, these spans nest inside the agent's own trace.

### Backtest design

Rolling origin: the held-out window is cut into blocks of `--horizon` days (7 by default). Each block is forecast
from the history strictly before it, as if it were the day before, then compared with what really happened.

```text
history the model sees ──────────────┤ block 1: forecast 7 days, then compare
history the model sees ─────────────────────────────┤ block 2
history the model sees ────────────────────────────────────────────┤ block 3 …
```

| Variant | What it is |
|---|---|
| `seasonal_naive` | The same weekday one week earlier: the baseline to beat |
| `timestral` | Timestral on the history only |
| `timestral_calendar` | Adds day of week, bank holidays and school holidays |
| `timestral_calendar_events` | Adds the event flag (runs automatically once an events table is loaded) |

Metrics (`backtest_derek/metrics.py`), computed overall, per station, and for event days against other days when events
are known:

| Metric | Meaning |
|---|---|
| `wape` | Σ\|actual − q50\| / Σ actual: the error as a share of real traffic (lower is better) |
| `mae` | Mean absolute error, in entries per day |
| `coverage` | Share of real values inside q10–q90 (close to 80% when the range is honest) |
| `width` | Median of (q90 − q10) / actual: how wide the range is |
| `skill_vs_naive` | 1 − wape / wape of the baseline (above 0 means better than the baseline) |

## Modules

| File | Role | Main names |
|---|---|---|
| `forecast_derek/run.py` | The forecast pipeline and the contract entry point | `forecast_station_days()`, `forecast_run()`, `forecast_frame()`, `store_forecasts()` |
| `forecast_derek/model.py` | Loads Timestral once, runs it, returns 21 quantiles | `load_forecaster()`, `predict()` |
| `forecast_derek/data.py` | Daily entries per station from ClickHouse or the IDFM API | `load_daily()` |
| `forecast_derek/covariates.py` | Covariates known in advance | `calendar_covariates()`, `bank_holidays()`, `event_flags()` |
| `forecast_derek/stations.py` | Venue → station ids (IDFM `id_zdc`, checked) | `VENUE_STATIONS`, `STATION_NAMES` |
| `forecast_derek/db.py` | ClickHouse client; queries and inserts traced as spans | `query_df()`, `insert_df()`, `has_table()`, `run_sql_file()` |
| `forecast_derek/config.py` | Reads `.env`; local cache folder | `env()`, `TIMESTRAL_MODEL`, `DATA_DIR` |
| `forecast_derek/__main__.py` | Command line: `python -m forecast_derek` | |
| `backtest_derek/run.py` | Rolling-origin backtest, baseline, storage, Langfuse scores | `backtest()`, `run_backtest()`, `seasonal_naive()` |
| `backtest_derek/metrics.py` | WAPE, MAE, coverage, width, skill, worst misses | `score()`, `summary_table()`, `long_scores()`, `worst_misses()` |
| `backtest_derek/__main__.py` | Command line: `python -m backtest_derek` | |
| `sql_derek/forecasts.sql` | The `forecasts` table | |
| `sql_derek/backtest_scores.sql` | The `backtest_scores` table | |

## Services

| Service | What it does here | Where in the code | Settings in `.env` |
|---|---|---|---|
| **Timestral** (Mistral, open weights) | Produces every forecast: zero-shot, on CPU, 21 quantiles, covariates known in advance | `forecast_derek/model.py` | `TIMESTRAL_MODEL` (default `mistralai/Timestral-28M`; our runs use `mistralai/Timestral-209M`) |
| **ClickHouse Cloud** | Reads ridership, calendar and events; stores forecasts and backtest scores | `forecast_derek/db.py`, `sql_derek/` | `CLICKHOUSE_HOST`, `CLICKHOUSE_PORT`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD` (optional: `CLICKHOUSE_DATABASE`, `CLICKHOUSE_SECURE`) |
| **Langfuse Cloud** | One trace per run; SQL, IDFM and Timestral calls as spans; backtest metrics as scores | `@observe` in `db.py`, `data.py`, `model.py`, `run.py`, `backtest_derek/run.py` | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`) |
| **IDFM open data** | Fallback source of daily entries, no key needed, until `ridership_daily` is loaded | `forecast_derek/data.py` | none |
| **Mistral Large 4** | Not called in these folders: the orchestrator in `agents/` decides what to forecast and calls `forecast_station_days()` | `agents/` | `MISTRAL_API_KEY` |

Without ClickHouse settings the forecast still runs on IDFM data and prints its result; `--store` needs ClickHouse.
Without Langfuse keys tracing is off and everything else works.

## ClickHouse tables

### `forecasts`: one row per run, station and target day

| Column | Meaning |
|---|---|
| `run_id` | One forecast run (for a backtest, its `backtest_id`) |
| `trace_id` | The Langfuse trace that produced the row |
| `created_at` | When the forecast was made (UTC) |
| `purpose` | `live` or `backtest` |
| `model`, `model_size` | e.g. `mistralai/Timestral-209M`, `209M` |
| `covariates_used` | e.g. `['day_of_week', 'bank_holiday']` |
| `station_id`, `station_name` | IDFM `id_zdc` and a readable name |
| `origin_day` | The last day of history the model saw |
| `target_day`, `horizon` | The forecast day, and how many days after `origin_day` it is |
| `normal_entries` | Median of the last 8 same weekdays: the reference for "× normal" |
| `q01` … `q99` | 21 quantiles of daily entries |

### `backtest_scores`: one row per backtest, variant, segment and metric

`backtest_id`, `trace_id`, `created_at`, `window_start`, `window_end`, `horizon_days`, `model`, `variant`,
`segment` (`all`, `event_days`, `other_days`, `station:<id_zdc>`), `metric` (`n`, `mae`, `wape`, `coverage`,
`width`, `skill_vs_naive`), `value`.

### Queries

Latest live forecast per station for one day, with the ratio to a normal day (what `GET /api/stations/crowd` needs):

```sql
SELECT station_name, target_day,
       round(q10) AS q10, round(q50) AS q50, round(q90) AS q90,
       round(q50 / normal_entries, 2) AS ratio_q50,
       round(q90 / normal_entries, 2) AS ratio_q90,
       model_size
FROM forecasts
WHERE purpose = 'live' AND target_day = '2026-12-05'
ORDER BY created_at DESC
LIMIT 1 BY station_id;
```

Headline metrics of a backtest:

```sql
SELECT variant,
       round(anyIf(value, metric = 'wape'), 3) AS wape,
       round(anyIfOrNull(value, metric = 'coverage'), 3) AS coverage_q10_q90,
       round(anyIfOrNull(value, metric = 'skill_vs_naive'), 3) AS skill_vs_naive
FROM backtest_scores
WHERE backtest_id = '298fcfb0-f559-4a5d-aad8-69feb641014a' AND segment = 'all'
GROUP BY variant
ORDER BY wape;
```

Error per station:

```sql
SELECT replaceOne(segment, 'station:', '') AS station_id, variant, round(value, 3) AS wape
FROM backtest_scores
WHERE backtest_id = '298fcfb0-f559-4a5d-aad8-69feb641014a' AND metric = 'wape' AND segment LIKE 'station:%'
ORDER BY station_id, wape;
```

## Langfuse

A forecast run:

```text
forecast                       tool    run_id, stations, model, rows stored
├── forecast.frame             chain   origin day, covariates used, q10/q50/q90 of the first day
│   ├── idfm.daily_entries     tool    one per station (or clickhouse.query on ridership_daily)
│   ├── clickhouse.query       tool    calendar_daily and events tables, when loaded
│   └── timestral.forecast     tool    model, series, context and horizon steps, seconds
└── clickhouse.insert          tool    forecasts, rows
```

A backtest run is one `backtest` trace holding one `forecast.frame` → `timestral.forecast` pair per block and
variant, then two `clickhouse.insert` spans (`forecasts`, `backtest_scores`). Its scores are `wape_<variant>`,
`coverage_q10_q90_<variant>` and `skill_vs_naive_<variant>`.

## Usage

### Setup

```bash
python3 -m venv .venv && source .venv/bin/activate   # Python 3.11 to 3.13
pip install -r forecast_derek/requirements.txt
cp .env.example .env                                 # then fill in the ClickHouse and Langfuse keys
```

The first run downloads the Timestral weights from Hugging Face (Timestral-28M is about 110 MB, Timestral-209M about
840 MB). Run every command from the repository root.

### Forecast

```bash
# Accor Arena stations on the demo night, printed only
python -m forecast_derek --venue "Accor Arena" --start 2026-12-05 --days 1

# Every venue station for a week, stored in ClickHouse
python -m forecast_derek --all-venues --start 2026-12-05 --days 7 --store --model mistralai/Timestral-209M

# Without covariates, to compare
python -m forecast_derek --stations 71607 --start 2026-12-05 --no-events --no-calendar
```

It prints q10, q50 and q90 per station and day, the `run_id` when stored, and the link to the Langfuse trace.

### Backtest

```bash
# All venue stations, 7-day blocks
python -m backtest_derek --start 2026-01-01 --end 2026-06-30

# One venue, 14-day blocks
python -m backtest_derek --venue "Stade de France" --start 2026-04-01 --end 2026-06-30 --horizon 14

# Print only, nothing written to ClickHouse
python -m backtest_derek --start 2026-04-01 --end 2026-06-30 --no-store
```

Any window the data covers works, so a holdout the judges pick can be run live. The output shows the metrics per
variant, event days when known, the 10 worst misses and the Langfuse link; every row is also saved to
`data/backtest_derek/<backtest_id>.csv`. With the IDFM fallback the data starts on 1 July 2025, so start the window a few
months later to leave history before it.

### From Python (agents)

```python
from datetime import date
from forecast_derek import forecast_station_days

run_id = forecast_station_days(["71607", "71576"], start=date(2026, 12, 5), horizon_days=1)
# The rows are in ClickHouse: SELECT * FROM forecasts WHERE run_id = '<run_id>'
```

`forecast_run()` takes the same arguments plus `with_calendar` and `store`, and returns the rows and the Langfuse trace
id as well.

### Station ids

Stations are joined on the IDFM `id_zdc` code: one code per interchange, all lines included. IDFM labels are
abbreviated (e.g. `COUR ST-EMILI.`), so always join on the id.

| Venue | Stations (`id_zdc`) |
|---|---|
| Accor Arena | Bercy `71607`, Cour Saint-Émilion `71576` |
| Stade de France | La Plaine–Stade de France `72211`, Stade de France–Saint-Denis `72206`, Saint-Denis–Porte de Paris `72285` |
| Parc des Princes | Porte de Saint-Cloud `71084`, Exelmans `71124`, Porte d'Auteuil `71169` |
| Paris La Défense Arena | La Défense `71517`, Esplanade de La Défense `71485` |
| Roland-Garros / Jean-Bouin | Porte d'Auteuil `71169`, Michel-Ange–Molitor `73658` |

The example in `docs/contracts.md` uses `71135`, which is Gare d'Austerlitz; Bercy is `71607`.

## Results so far

As of 5 December 2026, on the IDFM fallback data (July 2025 to June 2026), with Timestral-209M.

**Backtest, 1 January → 30 June 2026**, 11 stations, 7-day blocks, 1,983 station-days
(`backtest_id` `298fcfb0-f559-4a5d-aad8-69feb641014a`):

| Variant | WAPE | MAE (entries/day) | Inside q10–q90 | Skill vs baseline |
|---|---|---|---|---|
| `seasonal_naive` | 13.7% | 3,620 | — | — |
| `timestral` | 10.4% | 2,756 | 82.6% | +23.8% |
| `timestral_calendar` | 10.4% | 2,762 | 81.5% | +23.7% |

On April–June 2026 alone, the calendar covariates help: 9.8% with them against 11.3% without (baseline 15.8%).

The biggest misses across both runs, shown on purpose:

- **Weekend closures**, most likely for RER works, at La Plaine–Stade de France (14–15 February, 21–22 March, 23 May)
  and Stade de France–Saint-Denis (6–7 June): almost no entries against forecasts of several thousand. Nothing tells
  the model about closures yet.
- **Bank holidays at the stadium stations** (1 January, Easter Monday 6 April, Ascension 14 May) for the model without
  covariates, and May Day at Bercy (10,464 entries against 20,988 forecast) even with them.
- **Just after Roland-Garros** at Porte d'Auteuil (8–9 June): the model still expected tournament crowds. This is what
  the event covariate is for.

**Live forecast**, every venue station from 5 to 11 December 2026: `run_id` `3a3013e1-5622-4821-be47-b5543f139e0f`,
77 rows.

## Known limits

- **Data delay.** IDFM updates the data twice a year (end of February, end of August), so on 5 December 2026 the
  latest day is 30 June 2026. A forecast for 5 December is therefore 158 days ahead: the weekly pattern fades and
  the range is wide (Bercy: 16,000 to 27,000 entries). The backtest uses 7-day blocks, which is the realistic use
  once data is fresh.
- **Entries only.** Validations count people entering a station, not exits or how full the trains are. A concert
  crowd shows up as entries at the venue's stations after the show.
- **Daily, not hourly.** The hourly split (daily forecast × hourly profile of the day type) happens downstream; the
  profiles are averages, so an event-night peak is under-estimated.
- **"Normal" includes past events.** `normal_entries` does not leave out event days yet, so at stadium stations the
  normal Saturday is inflated (La Plaine–Stade de France forecast at 0.48× normal on 5 December). Leaving them out
  needs `events_history`.
- **Twelve months of history** with the IDFM fallback, so no yearly pattern yet; `ridership_daily` (2022 onwards)
  fixes that.
- **Timestral is not callable from our ClickHouse service** (no such function in `system.functions`), so it runs in
  Python next to ClickHouse and writes back.
- **Disruptions are not a covariate**: there is no history of them. They are handled downstream by redistributing the
  load (see [`docs/architecture.md`](../docs/architecture.md)).

## Next

- **D12, scored evals** in `evals_derek/`: a rule check (the recommended route never uses a disrupted line, 0 or 1) and an
  LLM-as-judge with Mistral (explanation clear, range shown, trade-off stated), as scores on the agent traces.
- **Event covariate** in the backtest once `events_history` is loaded: `timestral_calendar_events` appears on its own,
  with metrics split between event days and other days.
- **Longer history** from `ridership_daily`, and backtest metrics recomputed in SQL from `forecasts` joined with
  `ridership_daily`.
- Ideas for agent-in-the-loop backtesting: [`derek/backtesting-with-agents.md`](../derek/backtesting-with-agents.md).

## Built during the event

Everything in `forecast_derek/`, `backtest_derek/`, `sql_derek/forecasts.sql` and `sql_derek/backtest_scores.sql` was written on
5 December 2026, during the hackathon.
