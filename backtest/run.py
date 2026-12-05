"""Rolling-origin backtest on days the model never saw.

For every block of `horizon` days in [start, end], each variant forecasts the block from the history strictly
before it, then the forecast is compared with what actually happened:

- seasonal_naive              same weekday one week earlier (the baseline to beat)
- timestral                   Timestral, no covariates
- timestral_calendar          + day of week, bank and school holidays
- timestral_calendar_events   + event at a venue served by the station (when an events table is loaded)
"""

from __future__ import annotations

import uuid
from datetime import date

import pandas as pd

from forecast.covariates import event_flags
from forecast.data import load_daily
from forecast.run import forecast_frame

VARIANTS = {
    "timestral": {"with_calendar": False, "with_events": False},
    "timestral_calendar": {"with_calendar": True, "with_events": False},
    "timestral_calendar_events": {"with_calendar": True, "with_events": True},
}


def run_backtest(station_ids: list[str], start: date, end: date, horizon: int, model: str) -> pd.DataFrame:
    """One row per variant, station and target day, with the quantiles, `actual` and `is_event_day`."""
    station_ids = list(station_ids)
    history = load_daily(station_ids)
    days = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="D")
    events = event_flags(station_ids, days)
    variants = dict(VARIANTS) if events is not None else {k: v for k, v in VARIANTS.items() if not v["with_events"]}

    frames = []
    for block_start in pd.date_range(days[0], days[-1], freq=f"{horizon}D"):
        block_days = min(horizon, (days[-1] - block_start).days + 1)
        seen = history.loc[history.index < block_start]  # the model never sees the block it forecasts
        for variant, flags in variants.items():
            frame = forecast_frame(station_ids, block_start.date(), block_days, model=model, history=seen, **flags)
            frames.append(frame.assign(variant=variant))
        frames.append(seasonal_naive(seen, block_start, block_days))

    result = pd.concat(frames, ignore_index=True)
    actuals = history.stack().rename("actual").reset_index().rename(columns={"level_1": "station_id"})
    actuals["target_day"] = actuals["day"].dt.date
    result = result.merge(actuals[["station_id", "target_day", "actual"]], on=["station_id", "target_day"], how="left")
    result["is_event_day"] = False
    if events is not None:
        event_days = events.stack().rename("flag").reset_index().rename(columns={"level_0": "day", "level_1": "station_id"})
        event_days = {(r.station_id, r.day.date()) for r in event_days.itertuples() if r.flag > 0}
        result["is_event_day"] = [(s, d) in event_days for s, d in zip(result["station_id"], result["target_day"])]
    result["backtest_id"] = str(uuid.uuid4())
    return result


def seasonal_naive(seen: pd.DataFrame, block_start: pd.Timestamp, block_days: int) -> pd.DataFrame:
    """Baseline: each target day gets the value of the last observed same weekday before the block."""
    rows = []
    for station_id in seen.columns:
        observed = seen[station_id].dropna()
        for offset in range(block_days):
            target = block_start + pd.Timedelta(days=offset)
            same_weekday = observed[observed.index.dayofweek == target.dayofweek]
            value = float(same_weekday.iloc[-1]) if len(same_weekday) else float("nan")
            rows.append({"station_id": station_id, "target_day": target.date(), "q50": value})
    frame = pd.DataFrame(rows)
    frame["variant"] = "seasonal_naive"
    return frame
