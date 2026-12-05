# Backtest

Rolling-origin backtest of the Timestral forecasts against a seasonal-naive baseline, on any window the model never saw:

```bash
python -m backtest_derek --start 2026-01-01 --end 2026-06-30
```

Design, metrics, tables, Langfuse scores and results: see [`forecast_derek/README.md`](../forecast_derek/README.md#backtest-design).
