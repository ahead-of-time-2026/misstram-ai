# MissTram in five answers

The five questions we expect from the jury, answered with the numbers we measured on 5 December 2026. Team results
come from `backtest/results.md` and `evals/results.md` on `main`; control-room results come from this folder.

## 1. What data, how do we evaluate, how accurate is it?

**Data**: all of it is open, and all of it lands in ClickHouse.

| Data | Source | Used for |
|---|---|---|
| Daily entries per station (validations summed over ticket types) | IDFM open data, 2023 → 30 June 2026 | The series Timestral forecasts |
| Hourly profiles (share of a day's entries per hour, by day type) | IDFM open data, per quarter | Hourly split, live check |
| Daily rain and maximum temperature in Paris | Open-Meteo archive | Covariates |
| Bank and school holidays | Computed / calendar API | Covariates |
| Big events at the venues | Hand-built `events_history`, Que faire à Paris; past event days detected in the data | Covariate |
| Strikes | Team covariate table | Covariate |
| Line disruptions | PRIM traffic info + injected incidents | Redistribution rule |

**Evaluation**: a rolling-origin backtest on days the model never saw. Each block is forecast from a context that ends
the day before it. Covariates are only what is known in advance; weather is the observed weather of the day, since
archived forecasts don't exist, so weather variants are slightly optimistic. The baseline to beat is seasonal naive
(the same weekday a week earlier). The headline metric is **WAPE** (sum of absolute errors ÷ sum of actuals); MAPE is
broken by closure days with near-zero entries. The range is checked by **coverage**: q10–q90 should hold 80% of
actuals. Results are split into event days and normal days, with an ablation per covariate family, and the worst
misses are listed with their cause. In the control room, every replay is also scored against what really happened.

**Accuracy**: team backtest, April–June 2026, 11 stations, 993 station-days, Timestral-209M:

| Forecast | WAPE | Inside q10–q90 |
|---|---|---|
| Timestral, all covariates | **8.3%** | **83.3%** |
| Timestral, no covariates | 11.1% | 82.3% |
| Seasonal naive | 15.7% | — |

Timestral with covariates makes **47% less error** than the baseline, and its range is calibrated (83% against an 80%
target). Derek's backtest (January–June 2026, 7-day blocks, 1,983 station-days, one year of context) agrees: 10.4%
against 13.7% for the baseline, and 82.6% inside q10–q90.

## 2. Beyond Timestral: how do the agent and the human make it more accurate?

**Rule: Timestral produces every number. The agent and the human improve what goes *in* (calendar, weather, data
quality) and judge what comes *out*. They never edit a forecast.**

| Lever | Who | How | Measured |
|---|---|---|---|
| Event calendar → `event_flag` | Agent reads it; operator adds or confirms an event | Timestral learns the uplift from past event days in its context | Team, event days: WAPE **37.9% → 7.2%**, inside q10–q90 **22% → 100%** (9 station-days). Control room, Stade de France 23–24 May: WAPE **62.8% → 53.0%**, inside q10–q90 **50% → 75%** |
| Holidays | Agent | Bank and school holiday covariates | Team ablation: without them WAPE rises from 8.3% to 10.8% |
| Weather | Agent | Rain and temperature covariates | No gain overall (8.2% without it, 8.3% with), helps on event days (9.7% → 7.2%); 25 mm of rain at Bercy moves the median −6%, so no action |
| Data quality | Agent flags, operator labels | A day under 5% of normal is a closure or a data gap: left out of scores, shown to the operator | La Plaine–Stade de France, 23 May: 3 entries, flagged |
| Disruptions | Agent rule, operator sets the share | The closed station's forecast volume moves to nearby stations; the band widens to q05–q95 | Not backtested: there is no history of incidents |
| Live check | ClickHouse + agent | The day so far is compared with the band every hour; above q90 → re-plan | Stade de France–Saint-Denis, 23 May: above the no-event q90 by 23:00 |
| Size of the action | Operator | Each action comes sized at the median and at the q90 | 24 May: the q90 (17,757) covered the actual (15,243); the median (3,317) did not |

## 3. Who acts, and how does Langfuse measure it?

| The agent does alone | The operator decides | Only after approval (sandbox) |
|---|---|---|
| Read data, choose stations and covariates, call Timestral, build the scenario, rate the crowd, draft actions, monitor, flag data gaps, run the live check | Approve, edit or reject each action; pick the size (median or q90); add or confirm a signal; set scenario assumptions; label data gaps | Broadcasts, extra staff, extra trains, crowd control |

**Langfuse**: each agent run is one trace. Its spans are `clickhouse.query`, `open_meteo.daily`,
`forecast.frame` → `timestral.forecast`, and `mistral.draft` (a generation with its tokens). Scores on the trace:

| Score | Who writes it | Meaning |
|---|---|---|
| `policy_check` | Agent | 1 if every proposal comes from the action catalogue (**1.0 on every run so far**) |
| `drafts_grounded` | Agent | Share of Mistral drafts that passed the kind and number checks |
| `replay_wape_*`, `replay_coverage_*` | Agent, once actuals exist | Forecast vs what really happened, with and without the signal |
| `human_decision` | Operator | Approved 1, edited 0.5, rejected 0: the operator scores the agent |
| Team evals | Eval runner | Rule checks 0/1 and an LLM judge (1–5) on 10 scenarios: **judge average 4.2**, 9 of 10 scenarios pass every rule; **0.0935 EUR** for the ten runs |

The *Scorecard (Langfuse)* tab reads these scores back from the Langfuse API, next to the operator's decisions per
action from ClickHouse.

## 4. ClickHouse, and near real time

- **Everything lands in ClickHouse**: ridership, covariates, every forecast (with `created_at` and model size), agent
  outputs, operator decisions, sandbox messages and eval results.
- **Near real time** ([`sql_derek/realtime.sql`](../sql_derek/realtime.sql), [`realtime.py`](realtime.py)):
  1. Validations land in `validations_live` as they happen.
  2. The materialized view `live_station_hour_mv` sums them per station and hour **at insert time**
     (SummingMergeTree), so the live check never scans raw rows.
  3. **One SQL query** joins the hourly totals with the run's forecasts and the IDFM hourly profile: entries so far
     against q10, q50, q90 × the share of a normal day before this hour → *inside*, *above q90* or *below q10*.
- **Measured**: streaming 42 rows, materialized view included, takes about **340 ms**; the live check query takes
  about **40 ms**. The agent can run it every minute.
- **Production path**: the gates' stream would arrive through a Kafka table engine or ClickPipes into the same table.
  IDFM's open data lags by months, so the demo replays a real day instead.
- **SQL does the heavy lifting** elsewhere too: venue → stations, redistribution of a closed line's load, the hourly
  split, backtest metrics. Timestral is not callable inside our ClickHouse service, so it runs in Python next to it
  and writes back.

## 5. What did we achieve?

- **Accuracy**: 8.3% WAPE against 15.7% for the baseline (47% less error), with a calibrated range (83% inside
  q10–q90).
- **Events**: on event days, 7.2% WAPE with the event calendar against 37.9% without it.
- **A safe agent**: `policy_check` 1.0 on every run; LLM judge 4.2 out of 5; numbers in drafts come only from the facts;
  nothing leaves the sandbox without a human.
- **Cost and speed**: about 0.009 EUR per agent run; 30–70 s per run with Mistral Large 4's thinking; 40 ms for a live
  check in ClickHouse.
- **Traceable**: every forecast, decision and action is in ClickHouse, and every run is a Langfuse trace with scores.

**Limits we state openly**: IDFM data stops on 30 June 2026, so the demos replay past days. There are only 9 event
station-days in the team backtest, so that row is an anecdote. Archived weather forecasts don't exist, so the
backtest uses observed weather. The live feed is a replay of the day's total spread over the hourly profile.
