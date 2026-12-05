# Backtest results

Window 2026-04-01 to 2026-06-30, model Timestral-209M, 11 stations.
Each 28-day chunk is forecast from a context that ends the day before it; the window is never in the context.
Weather is the observed weather of the day (archived forecasts do not exist), so the covariate variants are
slightly optimistic on rain and temperature. Events, holidays and strikes are known in advance.
Ablation rows remove one family of covariates from the full set. "Event days" are station-days with an event
at a linked venue. The seasonal naive baseline has no quantiles, so its coverage and pinball are empty.

MAPE is dominated by station-days with near-zero entries (closures: a station's minimum day is 3 entries), so
WAPE (sum of absolute errors over sum of actuals) is the fairer headline. Only 12 station-days carry an event flag in
this window (venue stations only, events_history is hand-built), so the event-day rows are an anecdote, not a
statistic. With the 209M model all twelve fall inside q10-q90 when events are known and only 17-25% do
without them. The 3 and 8 April PSG matches (26k entries each) are caught by the band. The 22 April match is
deliberately left out of events_history to show what a missing event does: its spike (24k) is missed.

### all

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball | MAE 28M | WAPE % 28M | q10-q90 % 28M |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 993 | 2,215 | 374.5 | 8.3 | 83.7 | 91.6 | 843 | 2,740 | 10.2 | 82.4 |
| Timestral, no covariates | 993 | 2,965 | 409.6 | 11.1 | 82.3 | 90.1 | 1,123 | 3,074 | 11.5 | 82.7 |
| Ablation: without events | 993 | 2,213 | 383.2 | 8.2 | 83.2 | 91.5 | 850 | 2,751 | 10.3 | 82.4 |
| Ablation: without weather | 993 | 2,197 | 358.0 | 8.2 | 84.0 | 91.3 | 831 | 2,673 | 10.0 | 81.8 |
| Ablation: without holidays | 993 | 2,878 | 402.3 | 10.7 | 83.3 | 91.0 | 1,098 | 3,183 | 11.9 | 82.9 |
| Ablation: without strikes | 993 | 2,201 | 378.1 | 8.2 | 83.8 | 91.5 | 839 | 2,739 | 10.2 | 82.2 |
| Seasonal naive (same weekday last week) | 985 | 4,221 | 858.8 | 15.7 | - | - | - | 4,221 | 15.7 | - |

### event days

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball | MAE 28M | WAPE % 28M | q10-q90 % 28M |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 12 | 877 | 10.0 | 8.2 | 100.0 | 100.0 | 335 | 3,883 | 36.5 | 25.0 |
| Timestral, no covariates | 12 | 3,655 | 29.2 | 34.4 | 25.0 | 41.7 | 1,424 | 3,698 | 34.8 | 16.7 |
| Ablation: without events | 12 | 3,925 | 31.4 | 36.9 | 16.7 | 41.7 | 1,593 | 4,137 | 38.9 | 0.0 |
| Ablation: without weather | 12 | 1,091 | 13.1 | 10.3 | 100.0 | 100.0 | 362 | 3,741 | 35.2 | 25.0 |
| Ablation: without holidays | 12 | 1,033 | 10.9 | 9.7 | 100.0 | 100.0 | 353 | 3,437 | 32.3 | 33.3 |
| Ablation: without strikes | 12 | 866 | 10.0 | 8.1 | 100.0 | 100.0 | 335 | 3,879 | 36.5 | 25.0 |
| Seasonal naive (same weekday last week) | 12 | 3,886 | 35.2 | 36.6 | - | - | - | 3,886 | 36.6 | - |

### normal days

| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball | MAE 28M | WAPE % 28M | q10-q90 % 28M |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Timestral, all covariates | 981 | 2,231 | 379.0 | 8.3 | 83.5 | 91.5 | 850 | 2,726 | 10.1 | 83.1 |
| Timestral, no covariates | 981 | 2,957 | 414.2 | 10.9 | 83.0 | 90.7 | 1,120 | 3,066 | 11.3 | 83.5 |
| Ablation: without events | 981 | 2,192 | 387.5 | 8.1 | 84.0 | 92.2 | 841 | 2,734 | 10.1 | 83.4 |
| Ablation: without weather | 981 | 2,211 | 362.2 | 8.2 | 83.8 | 91.2 | 837 | 2,660 | 9.8 | 82.5 |
| Ablation: without holidays | 981 | 2,900 | 407.1 | 10.7 | 83.1 | 90.9 | 1,107 | 3,180 | 11.8 | 83.5 |
| Ablation: without strikes | 981 | 2,218 | 382.6 | 8.2 | 83.6 | 91.4 | 846 | 2,725 | 10.1 | 82.9 |
| Seasonal naive (same weekday last week) | 973 | 4,225 | 869.0 | 15.6 | - | - | - | 4,225 | 15.6 | - |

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
