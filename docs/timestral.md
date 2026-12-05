# Timestral cheat sheet

Repo: https://github.com/mistralai/timestral (Apache-2.0). Weights on Hugging Face:
`mistralai/Timestral-5M`, `-28M`, `-123M`, `-209M` (download early, the big one is ~837 MB).

```bash
pip install git+https://github.com/mistralai/timestral.git   # Python >= 3.10, torch >= 2.4
```

```python
from timestral import TimestralForecaster  # check exact import path in the repo
forecaster = TimestralForecaster.from_pretrained("mistralai/Timestral-28M")
forecast = forecaster.forecast(
    context,                      # (B, V, T)  series × variates × time
    prediction_length=H,
    past_covariates=past,         # (B, C_past, T)      known over the context only
    known_covariates=known,       # (B, C_known, T + H) known over context AND horizon (events, holidays)
    # categorical_past_covariates=codes_past, categorical_known_covariates=codes_known  (numeric codes, NaN = missing)
)
forecast.median                   # (B, V, H)
forecast.quantile(0.9)
forecast.quantiles                # (B, V, H, 21), levels 0.01, 0.05, 0.1 … 0.9, 0.95, 0.99
```

- Multivariate: variates of one series are forecast jointly.
- Covariates condition the forecast; they are not forecast themselves. 0/1 known covariates are read as indicators
  → perfect for `event_tonight`, `school_holiday`, `bank_holiday`.
- Context capped at 32,768 steps (most recent kept). Long horizons are decoded block by block (1,024 steps).
- **No static features** (e.g. station capacity): handle in the agent or repeat as a constant covariate.
- **No anomaly function**: derive from quantiles (actual outside q01–q99).
- **No ClickHouse/SQL integration in the repo.** The organizers say forecasting "runs inside SQL" → ask the ClickHouse
  mentors whether the cluster exposes a Timestral function and whether it accepts covariates. Fallback: a Python
  service that reads from ClickHouse, calls Timestral, and writes forecasts back.
- Speed on CPU: use 28M for batches over all stations, 209M only for the stations in the demo scenario.
  Always store the model size with each forecast (rule 2).
