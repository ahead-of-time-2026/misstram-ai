# Backtest results

Window 2026-04-01 to 2026-06-30, model Timestral-28M, 11 stations.
Each 28-day chunk is forecast from a context that ends the day before it; the window is never in the context.
Weather is the observed weather of the day (archived forecasts do not exist), so the covariate variants are
slightly optimistic on rain and temperature. Events, holidays and strikes are known in advance.
Ablation rows remove one family of covariates from the full set. "Event days" are station-days with an event
at a linked venue. The seasonal naive baseline has no quantiles, so its coverage and pinball are empty.

MAPE is dominated by station-days with near-zero entries (closures: a station's minimum day is 3 entries), so
WAPE (sum of absolute errors over sum of actuals) is the fairer headline. Only 9 station-days carry an event flag in
this window (venue stations only, events_history is hand-built), so the event-day rows are an anecdote, not a
statistic: with all covariates Timestral does worse than seasonal naive on coverage there, and the match-day
chart shows the 8 April spike (26k entries against a q50 of 15.7k) falling far above q90.

### all

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball |
|---|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 993 | 2,743 | 397.8 | 10.2 | 82.2 | 90.6 | 1,012 |
| Timestral, no covariates | 993 | 3,074 | 398.5 | 11.5 | 82.7 | 89.5 | 1,173 |
| Ablation: without events | 993 | 2,751 | 422.3 | 10.3 | 82.4 | 90.9 | 1,016 |
| Ablation: without weather | 993 | 2,675 | 370.3 | 10.0 | 81.5 | 90.1 | 1,000 |
| Ablation: without holidays | 993 | 3,182 | 387.2 | 11.9 | 83.1 | 89.2 | 1,188 |
| Ablation: without strikes | 993 | 2,742 | 399.3 | 10.2 | 82.1 | 90.6 | 1,013 |
| Seasonal naive (same weekday last week) | 985 | 4,221 | 858.8 | 15.7 | - | - | - |

### event days

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball |
|---|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 9 | 3,944 | 33.6 | 38.9 | 11.1 | 44.4 | 1,484 |
| Timestral, no covariates | 9 | 3,556 | 29.0 | 35.1 | 22.2 | 55.6 | 1,383 |
| Ablation: without events | 9 | 4,158 | 34.6 | 41.0 | 0.0 | 44.4 | 1,619 |
| Ablation: without weather | 9 | 3,785 | 32.8 | 37.3 | 11.1 | 55.6 | 1,390 |
| Ablation: without holidays | 9 | 3,320 | 26.8 | 32.7 | 44.4 | 55.6 | 1,239 |
| Ablation: without strikes | 9 | 3,939 | 33.5 | 38.8 | 11.1 | 44.4 | 1,482 |
| Seasonal naive (same weekday last week) | 9 | 3,807 | 37.2 | 37.5 | - | - | - |

### normal days

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball |
|---|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 984 | 2,732 | 401.1 | 10.1 | 82.8 | 91.1 | 1,008 |
| Timestral, no covariates | 984 | 3,070 | 401.9 | 11.4 | 83.2 | 89.8 | 1,171 |
| Ablation: without events | 984 | 2,738 | 425.8 | 10.1 | 83.1 | 91.4 | 1,010 |
| Ablation: without weather | 984 | 2,665 | 373.4 | 9.9 | 82.1 | 90.4 | 996 |
| Ablation: without holidays | 984 | 3,181 | 390.5 | 11.8 | 83.4 | 89.5 | 1,188 |
| Ablation: without strikes | 984 | 2,731 | 402.6 | 10.1 | 82.7 | 91.1 | 1,008 |
| Seasonal naive (same weekday last week) | 976 | 4,225 | 866.4 | 15.6 | - | - | - |

## Five worst station-days (Timestral, all covariates)

| Station | Day | Actual | q10 / q50 / q90 | Error | Why |
|---|---|---:|---|---:|---|
| La Défense (Grande Arche) | 2026-04-06 (Mon) | 83,475 | 141,854 / 167,384 / 187,718 | 83,909 | bank holiday; actual below q01 |
| La Défense (Grande Arche) | 2026-05-01 (Fri) | 63,136 | 71,059 / 91,697 / 108,694 | 28,561 | bank holiday; actual inside q01-q99 |
| La Défense (Grande Arche) | 2026-04-24 (Fri) | 162,890 | 92,907 / 134,505 / 165,510 | 28,385 | school holiday; actual inside q01-q99 |
| La Défense (Grande Arche) | 2026-04-20 (Mon) | 191,152 | 125,963 / 164,830 / 188,768 | 26,322 | school holiday; actual inside q01-q99 |
| La Défense (Grande Arche) | 2026-05-11 (Mon) | 185,233 | 112,076 / 160,602 / 194,178 | 24,631 | rain 6 mm; actual inside q01-q99 |

## Match day

Match day chart: PSG - Liverpool FC (Champions League) on 2026-04-08.

![Match day](match_day.png)
