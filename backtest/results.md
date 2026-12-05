# Backtest results

Window 2026-04-01 to 2026-06-30, model Timestral-209M, 11 stations.
Each 28-day chunk is forecast from a context that ends the day before it; the window is never in the context.
Weather is the observed weather of the day (archived forecasts do not exist), so the covariate variants are
slightly optimistic on rain and temperature. Events, holidays and strikes are known in advance.
Ablation rows remove one family of covariates from the full set. "Event days" are station-days with an event
at a linked venue. The seasonal naive baseline has no quantiles, so its coverage and pinball are empty.

MAPE is dominated by station-days with near-zero entries (closures: a station's minimum day is 3 entries), so
WAPE (sum of absolute errors over sum of actuals) is the fairer headline. Only 9 station-days carry an event flag in
this window (venue stations only, events_history is hand-built), so the event-day rows are an anecdote, not a
statistic. With the 209M model all nine fall inside q10-q90 when events are known and only 22-33% do
without them; the 8 April PSG match (26k entries) is caught by the band, while the 3 April spike (26k, no
logged event) is missed.

### all

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball | MAE 28M | WAPE % 28M | q10-q90 % 28M |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 993 | 2,224 | 374.6 | 8.3 | 83.3 | 91.0 | 848 | 2,743 | 10.2 | 82.2 |
| Timestral, no covariates | 993 | 2,965 | 409.6 | 11.1 | 82.3 | 90.1 | 1,123 | 3,074 | 11.5 | 82.7 |
| Ablation: without events | 993 | 2,213 | 383.2 | 8.2 | 83.2 | 91.5 | 850 | 2,751 | 10.3 | 82.4 |
| Ablation: without weather | 993 | 2,205 | 358.0 | 8.2 | 83.7 | 90.9 | 836 | 2,675 | 10.0 | 81.5 |
| Ablation: without holidays | 993 | 2,887 | 402.4 | 10.8 | 83.1 | 90.6 | 1,103 | 3,182 | 11.9 | 83.1 |
| Ablation: without strikes | 993 | 2,210 | 378.2 | 8.2 | 83.4 | 91.1 | 844 | 2,742 | 10.2 | 82.1 |
| Seasonal naive (same weekday last week) | 985 | 4,221 | 858.8 | 15.7 | - | - | - | 4,221 | 15.7 | - |

### event days

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball | MAE 28M | WAPE % 28M | q10-q90 % 28M |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 9 | 728 | 8.9 | 7.2 | 100.0 | 100.0 | 336 | 3,944 | 38.9 | 11.1 |
| Timestral, no covariates | 9 | 3,523 | 29.2 | 34.7 | 33.3 | 44.4 | 1,348 | 3,556 | 35.1 | 22.2 |
| Ablation: without events | 9 | 3,848 | 32.0 | 37.9 | 22.2 | 44.4 | 1,535 | 4,158 | 41.0 | 0.0 |
| Ablation: without weather | 9 | 986 | 13.1 | 9.7 | 100.0 | 100.0 | 363 | 3,785 | 37.3 | 11.1 |
| Ablation: without holidays | 9 | 928 | 11.1 | 9.1 | 100.0 | 100.0 | 346 | 3,320 | 32.7 | 44.4 |
| Ablation: without strikes | 9 | 716 | 8.8 | 7.1 | 100.0 | 100.0 | 336 | 3,939 | 38.8 | 11.1 |
| Seasonal naive (same weekday last week) | 9 | 3,807 | 37.2 | 37.5 | - | - | - | 3,807 | 37.5 | - |

### normal days

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball | MAE 28M | WAPE % 28M | q10-q90 % 28M |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 984 | 2,237 | 377.9 | 8.3 | 83.1 | 91.0 | 852 | 2,732 | 10.1 | 82.8 |
| Timestral, no covariates | 984 | 2,960 | 413.1 | 11.0 | 82.7 | 90.5 | 1,121 | 3,070 | 11.4 | 83.2 |
| Ablation: without events | 984 | 2,198 | 386.5 | 8.1 | 83.7 | 92.0 | 844 | 2,738 | 10.1 | 83.1 |
| Ablation: without weather | 984 | 2,216 | 361.2 | 8.2 | 83.5 | 90.9 | 840 | 2,665 | 9.9 | 82.1 |
| Ablation: without holidays | 984 | 2,905 | 406.0 | 10.8 | 82.9 | 90.5 | 1,110 | 3,181 | 11.8 | 83.4 |
| Ablation: without strikes | 984 | 2,224 | 381.6 | 8.2 | 83.2 | 91.1 | 849 | 2,731 | 10.1 | 82.7 |
| Seasonal naive (same weekday last week) | 976 | 4,225 | 866.4 | 15.6 | - | - | - | 4,225 | 15.6 | - |

## Five worst station-days (Timestral, all covariates)

| Station | Day | Actual | q10 / q50 / q90 | Error | Why |
|---|---|---:|---|---:|---|
| La Défense (Grande Arche) | 2026-05-25 (Mon) | 92,035 | 49,640 / 61,558 / 78,934 | 30,477 | bank holiday; actual inside q01-q99 |
| La Défense (Grande Arche) | 2026-05-08 (Fri) | 98,417 | 52,486 / 69,591 / 87,341 | 28,826 | bank holiday; actual inside q01-q99 |
| La Défense (Grande Arche) | 2026-06-10 (Wed) | 181,920 | 188,849 / 204,714 / 216,774 | 22,794 | rain 5 mm; actual inside q01-q99 |
| La Défense (Grande Arche) | 2026-06-23 (Tue) | 186,935 | 186,937 / 209,376 / 223,035 | 22,441 | no known covariate explains it (unlogged closure, works or event?); actual inside q01-q99 |
| La Défense (Grande Arche) | 2026-06-29 (Mon) | 197,679 | 128,277 / 176,393 / 202,720 | 21,286 | no known covariate explains it (unlogged closure, works or event?); actual inside q01-q99 |

## Match day

Match day chart: PSG - Liverpool FC (Champions League) on 2026-04-08.

![Match day](match_day.png)
