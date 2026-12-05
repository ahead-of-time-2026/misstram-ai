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
from datetime import date, datetime, timezone

import pandas as pd
from langfuse import get_client, observe

from forecast_derek import db
from forecast_derek.covariates import event_flags
from forecast_derek.data import load_daily
from forecast_derek.run import forecast_frame, store_forecasts

from .metrics import long_scores, summary_table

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


@observe(name="backtest", as_type="chain", capture_input=False, capture_output=False)
def backtest(
    station_ids: list[str], start: date, end: date, horizon: int, model: str, store: bool = True
) -> tuple[pd.DataFrame, pd.DataFrame, str | None]:
    """Run the backtest as one Langfuse trace, store it in ClickHouse and score the trace.

    Returns (rows with forecasts and actuals, long table of scores, Langfuse trace id).
    """
    trace_id = get_client().get_current_trace_id()
    result = run_backtest(station_ids, start, end, horizon, model)
    backtest_id = result["backtest_id"].iloc[0]
    scores = long_scores(result)

    if store and db.configured():
        timestral_rows = result[result["variant"] != "seasonal_naive"]  # the baseline is not a Timestral forecast
        store_forecasts(timestral_rows, backtest_id, purpose="backtest", trace_id=trace_id)
        db.run_sql_file("sql_derek/backtest_scores.sql")
        db.insert_df("backtest_scores", scores.assign(
            backtest_id=backtest_id, trace_id=trace_id or "", created_at=datetime.now(timezone.utc),
            window_start=start, window_end=end, horizon_days=horizon, model=model,
        )[["backtest_id", "trace_id", "created_at", "window_start", "window_end", "horizon_days", "model",
           "variant", "segment", "metric", "value"]])

    overall = summary_table(result)
    window = f"{start} → {end}, {horizon}-day blocks, {len(station_ids)} stations, {model}"
    for variant, metrics in overall.iterrows():
        get_client().score_current_trace(name=f"wape_{variant}", value=float(metrics["wape"]), comment=window)
        if variant != "seasonal_naive":
            get_client().score_current_trace(
                name=f"coverage_q10_q90_{variant}", value=float(metrics["coverage"]), comment=window
            )
            get_client().score_current_trace(
                name=f"skill_vs_naive_{variant}", value=float(metrics["skill_vs_naive"]), comment=window
            )
    get_client().update_current_span(
        input={"station_ids": list(station_ids), "start": str(start), "end": str(end), "horizon": horizon,
               "model": model},
        output={"backtest_id": backtest_id, "overall": overall.round(4).to_dict("index")},
    )
    return result, scores, trace_id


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
