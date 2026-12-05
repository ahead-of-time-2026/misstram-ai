# Backtest

Rolling-origin backtest of the Timestral forecasts against a seasonal-naive baseline, on any window the model never saw:

```bash
python -m backtest --start 2026-01-01 --end 2026-06-30
```

Design, metrics, tables, Langfuse scores and results: see [`forecast/README.md`](../forecast/README.md#backtest-design).
