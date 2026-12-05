# MissTram

Before a concert or a match, MissTram forecasts how crowded each Paris metro and RER station will be, using four
and a half years of ridership data (2022 to June 2026), events, weather, holidays and live disruptions. It suggests the fastest, least crowded
route to travelers, and drafts crowd-control actions for operators with the forecast range alongside. Nothing goes
out until a human approves it.

Built at the "Ahead of Time" hackathon (Mistral AI x ClickHouse, Paris, 5 December 2026) by Guillaume, Greg, Lenny,
Derek and Noah.

Demo video: [watch](https://github.com/ahead-of-time-2026/paris-crowd-forecast/blob/main/docs/videos/misstram-demo.mp4) · Langfuse project: [cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb) ·
Example run: [operator run with line 9 closed](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/382c8da7cf4cc402be67c9da8eeb649e)

## How it works

```mermaid
flowchart LR
    subgraph Sources
        A[IDFM ridership]
        B[Open-Meteo weather]
        C[Holiday calendars]
        D[Events: Que faire à Paris]
        E[PRIM / Navitia: disruptions, itineraries]
    end
    Sources --> CH[(ClickHouse)]
    CH --> T[Timestral forecasts<br/>stored with created_at and model size]
    T --> CH
    subgraph Agents
        O[Orchestrator<br/>Mistral Large 4] --> X[Context]
        O --> DI[Disruption]
        O --> CR[Critic]
        O --> DR[Drafter]
    end
    O -- "decides what to forecast" --> T
    CH <--> Agents
    Agents --> API[FastAPI]
    API --> TV[Traveler view]
    API --> OV[Operator view]
    OV -- "after human approval" --> SB[(sandbox_messages)]
    Agents -. traces .-> LF[Langfuse]
    T -. spans .-> LF
```

The orchestrator (Mistral Large 4) receives a trigger or a question, decides through a tool call which stations,
which day, which Timestral model size and which covariates to forecast, then delegates. Every number shown to a user
is a Timestral quantile (or a sum of them) or a time from the journey planner. Handoffs between agents are typed JSON.

| Agent | Model | Role |
|---|---|---|
| Orchestrator | Mistral Large 4 | Decides what to forecast, delegates, makes the final call |
| Context | small Mistral | Collects events, weather and holidays for the target day |
| Disruption | small Mistral | Reads live traffic info or the injected incident, redistributes the closed line's load |
| Critic | Mistral Large 4 | Rejects ranges that are too wide, checks disrupted lines are avoided, caps redirected load |
| Drafter | small Mistral | Writes the traveler answer and the operator proposal |

Timestral and the journey planner are tools, not agents.

Where the system stops and asks:
- Operator actions (broadcasts, extra trains, staff) are only drafts. A human approves, edits or rejects each one;
  approved actions are written to the `sandbox_messages` table and go nowhere else.
- If the forecast range is too wide, the traveler answer says so and asks whether to favor speed or safety.

## Evidence

### Backtest on unseen data
Window 2026-04-01 to 2026-06-30, 11 stations, Timestral-209M. Each 28-day chunk is forecast from a context that ends
the day before, so the window is never in the context. Full tables (28M model, event days, ablations, five worst
misses): [`backtest/results.md`](backtest/results.md).

| All station-days (n = 993) | MAE | WAPE % | q10-q90 coverage % |
|---|---:|---:|---:|
| Timestral, all covariates | 2,215 | 8.3 | 83.7 |
| Timestral, no covariates | 2,965 | 11.1 | 82.3 |
| Seasonal naive (same weekday last week) | 4,221 | 15.7 | - |

| Event days only (n = 12) | MAE | WAPE % | q10-q90 coverage % |
|---|---:|---:|---:|
| Timestral, all covariates | 877 | 8.2 | 100 |
| Timestral, no covariates | 3,655 | 34.4 | 25 |
| Seasonal naive | 3,886 | 36.6 | - |

Only 12 station-days carry an event flag in this window, so the event rows are an anecdote, not a statistic. Among the
covariates, holidays matter most overall (removing them takes WAPE from 8.3 to 10.7); removing weather or events does
not change the overall score.

![PSG match days at Porte de Saint-Cloud, April 2026](backtest/match_day.png)

Dashed lines are the matches the model was told about (3, 8 and 19 April). The PSG - Nantes match of 22 April is
deliberately left out of the event list: without it, the forecast stays at a normal day and misses the spike.

### Disruption impact on real closures
No open dataset of incidents exists, so we measured six sourced planned closures (five on line 14, one on RER B)
against a baseline corrected for the network trend. The median share of lost entries that reappears at other-line
stations within 600 m is **1.16** (range 0.89-1.68 on line 14), which supports the redistribution rule (all of the
lost load moved to lines within 600 m). It also shows where the rule is weak: transfer stations lose 7-15 %, and
suburban sections have no station within 600 m. Details, sources and limits:
[`backtest/disruption_impact.md`](backtest/disruption_impact.md).

![Line 14 closure](backtest/disruption_impact.png)

### Scenario evaluations (Langfuse)
Ten scenarios (match or not, rain, holiday, disruption; traveler and operator sides). Each run is scored by rule checks
(0/1) and by a small-model judge (1-5). Full table and trace links: [`evals/results.md`](evals/results.md).

| | Result |
|---|---|
| Average judge score | 4.40 / 5 on live Timestral forecasts (operator answers 5/5; traveler answers 3-5, mostly for not stating the trade-off between routes) |
| Rule checks | all passed: disrupted lines avoided, operator actions pending until a human decides, ranges shown |
| Cost per run | about 0.005-0.010 USD (0.0734 USD for the 10 runs, agents only) |
| Latency per run | 26-56 s |

Demo scenario (`make demo`): after a line 9 incident is injected, the operator gets proposals with an option sized for
the q90 and one at the median. With `make demo ARGS="--side traveler"`, the routes avoid the closed section.

### ClickHouse scale
All data lives in ClickHouse, and SQL does the aggregation, the hourly split and the nearby-station search
(`geoDistance`). Approximate sizes at the time of submission: `ridership_daily` about 1.19 million rows,
`hourly_profile` about 508 thousand rows, 998 stations, and tens of thousands of stored forecasts.

## How the hackathon rules are met

| Rule | Where |
|---|---|
| Timestral makes every forecast; Mistral Large 4 decides what to forecast | `forecast/service.py` (Timestral), `agents/orchestrator.py` (tool call picks stations, horizon, model size, covariates) |
| Everything in ClickHouse, forecasts with `created_at` and model size | `sql/` (schema); tables `forecasts`, `agent_outputs`, `operator_decisions`, `sandbox_messages`, `backtest_metrics` |
| Everything in Langfuse | `common/tracing.py`, `agents/` (one trace per run; tools, SQL and Timestral calls as spans), `evals/` (scores, cost) |
| Backtest on unseen data and a CLI for the judges' holdout | `backtest/run.py` (`--start --end`), `backtest/forecast_any.py` (any CSV or table) |
| Nothing touches the real world | `api/` writes approved actions to `sandbox_messages` only, after a human decision |
| What we built during the event | Section at the end of this file |

## How to run

Requirements: Python with [uv](https://docs.astral.sh/uv/), Node.js for the web app, a ClickHouse instance, a Mistral
API key and a Langfuse project.

```bash
uv sync
cp .env.example .env     # then fill in the keys; never commit this file
```

`.env` keys: `MISTRAL_API_KEY`, `CLICKHOUSE_HOST`, `CLICKHOUSE_PORT`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`,
`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`, `PRIM_API_KEY`, plus model names and `USE_STUBS`.
ClickHouse Cloud is reached over HTTPS on port 443, not 8123. `USE_STUBS=false` (the default) runs on real Timestral
forecasts and live PRIM data; `USE_STUBS=true` replaces them with fixtures, for front-end work without keys only.

```bash
make ingest        # load IDFM ridership, profiles and stations into ClickHouse
make covariates    # build weather, holiday, strike and event covariates
make forecast      # run Timestral forecasts
make backtest START=2026-04-01 END=2026-06-30   # Timestral-209M by default
make api           # FastAPI on http://localhost:8000
make demo          # one live run: incident, plan, decision, Langfuse trace (waits for Enter)
make web           # web app on http://localhost:5181, connected to the API
make evals         # scenario evaluations, scored in Langfuse
```

Front end (traveler and operator views):

```bash
cd web
npm install
MISSTRAM_API=http://localhost:8000 npm run dev   # http://localhost:5181
```

Judges' holdout:

```bash
# any window of the stored ridership data
uv run python -m backtest.run --start 2026-04-01 --end 2026-06-30 --model 209M

# any daily series, from a CSV or a ClickHouse table
uv run python -m backtest.forecast_any --csv holdout.csv --id-col store --time-col date --value-col sales --horizon 14
```

Forecasts are written to the `forecasts` table with `created_at` and the model size.

## Data sources and licenses

| Data | Source | License |
|---|---|---|
| Daily entries per station, hourly profiles, station referential | [IDFM open data](https://data.iledefrance-mobilites.fr) | Open licence, see each dataset |
| Weather (history and forecast) | [Open-Meteo](https://open-meteo.com) | CC BY 4.0 |
| Bank holidays | [calendrier.api.gouv.fr](https://calendrier.api.gouv.fr) | Etalab open licence |
| School holidays | [data.education.gouv.fr](https://data.education.gouv.fr) | Etalab open licence |
| Upcoming events | [Que faire à Paris](https://opendata.paris.fr/explore/dataset/que-faire-a-paris-/) | ODbL |
| Live traffic info and itineraries | [PRIM](https://prim.iledefrance-mobilites.fr) (Navitia) | PRIM terms of use, API key required |

Past events used for the backtest were collected by hand from public announcements. Past closures are listed with
their sources in `backtest/disruption_impact.md`. Details of each source: [`docs/data-sources.md`](docs/data-sources.md).

## Honest limits

- The ridership data is daily. Hours come from IDFM day-type profiles applied to the daily forecast, not from hourly
  observations.
- The data counts entries, not people on board. Crowding on a platform or in a train is inferred, not measured.
- There is no open history of incidents. Disruption handling is a rule (move the closed line's load to lines within
  600 m), checked on 6 planned closures, 5 of them on the same line. Sudden incidents may behave differently.
- The "Waze effect" (too many travelers sent to the same alternative) is simulated, not measured.
- The backtest uses observed weather for the target day (archived forecasts do not exist), which flatters the
  covariate variants slightly. The q10-q90 band covers 83 % of days, close to its nominal 80 %, but only 12 event
  station-days fall in the window. The worst misses are La Défense on bank holidays and unlogged closures.
- An agent run takes about 25 to 55 seconds, mostly Mistral Large 4 reasoning on the plan, forecast choice and critic.
- The evaluation judge is a small model and tends to be lenient.
- Event hours from `events_upcoming` are stored in UTC and read as Paris time in the hourly split (1 h shift).
- Live PRIM disruptions whose station names do not match ours are logged and skipped.

## What we built during the event

Everything in this repository was written on 5 December 2026 during the hackathon: ingest, schema, forecast service,
backtest and holdout tools, agents, API, web app, evaluations and the disruption study.

Reused, not written by us: the open datasets listed above, Timestral (Mistral AI), Mistral models, ClickHouse,
Langfuse, and open-source libraries (FastAPI, React, Vite, pandas, NumPy and others listed in `pyproject.toml` and
`web/package.json`).

## Docs

[`docs/`](docs/) holds the architecture, API contracts, data sources and Timestral notes.
