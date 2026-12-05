"""Timestral forecast service: reads ClickHouse, calls Timestral, writes `forecasts`.

Every number comes from Timestral quantiles. The model sees daily station entries as the
target, known covariates over context and horizon (events, weather, calendar, strikes) and
the day of week as a categorical covariate. Stations are batched into one call.
"""
import time
import uuid
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

from common import clickhouse
from common.tracing import flush, get_langfuse, span

CONTEXT_DAYS = 730
QUANTILE_LEVELS = (0.01, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5,
                   0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.99)
QUANTILE_COLUMNS = [f"q{round(level * 100):02d}" for level in QUANTILE_LEVELS]
KNOWN_COVARIATES = ["event_flag", "event_size", "rain_mm", "temp_max",
                    "bank_holiday", "school_holiday", "strike_day"]
EVENT_COVARIATES = ["event_flag", "event_size"]

CONTEXT_SQL = """
SELECT station_id, day, entries FROM ridership_daily
WHERE station_id IN {stations:Array(UInt32)} AND day >= {ctx_start:Date} AND day < {start:Date}
"""
COVARIATES_SQL = """
SELECT station_id, day, event_flag, event_size, rain_mm, temp_max,
       bank_holiday, school_holiday, strike_day
FROM covariates_daily
WHERE station_id IN {stations:Array(UInt32)} AND day >= {ctx_start:Date} AND day <= {end:Date}
"""
EVENT_STATIONS_SQL = """
SELECT DISTINCT station_id FROM covariates_daily
WHERE station_id IN {stations:Array(UInt32)} AND event_flag = 1
  AND day >= {start:Date} AND day <= {end:Date}
"""


def repo_id(model: str) -> str:
    """Accept '28M', 'Timestral-28M' or 'mistralai/Timestral-28M'."""
    if "/" in model:
        return model
    return f"mistralai/{model if model.startswith('Timestral') else 'Timestral-' + model}"


def model_size(model: str) -> str:
    """Short size label stored with each forecast, e.g. '28M'."""
    return repo_id(model).rsplit("-", 1)[-1]


@lru_cache(maxsize=4)
def load_forecaster(model: str):
    """Load a Timestral checkpoint once per process."""
    from timestral import TimestralForecaster

    return TimestralForecaster.from_pretrained(repo_id(model))


def build_tensors(context: pd.DataFrame, covariates: pd.DataFrame, station_ids: list[int],
                  ctx_start: date, start: date, horizon_days: int, with_events: bool):
    """Shape SQL results into Timestral inputs: context (B,T), known (B,C,T+H), codes (B,1,T+H)."""
    days = pd.date_range(ctx_start, start + timedelta(days=horizon_days - 1))
    t = (start - ctx_start).days
    used = [c for c in KNOWN_COVARIATES if with_events or c not in EVENT_COVARIATES]
    ctx = np.full((len(station_ids), t), np.nan, dtype=np.float32)
    known = np.zeros((len(station_ids), len(used), len(days)), dtype=np.float32)
    codes = np.tile(days.day_of_week.to_numpy(dtype=np.float64), (len(station_ids), 1, 1))
    context = context.assign(day=pd.to_datetime(context["day"]))
    covariates = covariates.assign(day=pd.to_datetime(covariates["day"]))
    for i, sid in enumerate(station_ids):
        series = context[context.station_id == sid].set_index("day")["entries"]
        ctx[i] = series.reindex(days[:t]).to_numpy(dtype=np.float32)
        cov = covariates[covariates.station_id == sid].set_index("day").reindex(days)
        for j, name in enumerate(used):
            col = cov[name].astype("float32")
            # Weather not yet available for a horizon day: use the median of the context days.
            past = col.iloc[:t]
            known[i, j] = col.fillna(past.median() if past.notna().any() else 0.0).to_numpy()
    return ctx, known, codes, used


def run_timestral(model: str, ctx, known, codes, horizon_days: int, sql: str) -> np.ndarray:
    """One batched Timestral call, traced with model size, context length, horizon, duration and SQL."""
    forecaster = load_forecaster(model)
    info = {"model_size": model_size(model), "context_length": int(ctx.shape[-1]),
            "horizon": horizon_days, "batch": int(ctx.shape[0]), "sql": sql,
            "timestral_call": "forecaster.forecast(context, prediction_length, known_covariates, "
                              "categorical_known_covariates)"}
    with span("timestral_forecast", input=info) as obs:
        began = time.perf_counter()
        result = forecaster.forecast(ctx, prediction_length=horizon_days, known_covariates=known,
                                     categorical_known_covariates=codes)
        duration_ms = int((time.perf_counter() - began) * 1000)
        if obs is not None:
            obs.update(output={"duration_ms": duration_ms})
    return result.quantiles[:, 0].numpy()  # (B, H, 21)


def to_rows(quantiles: np.ndarray, station_ids: list[int], start: date, used: list[str],
            model: str, run_id: str) -> pd.DataFrame:
    """One row per station and day, quantile columns q01..q99."""
    rows = []
    for i, sid in enumerate(station_ids):
        for h in range(quantiles.shape[1]):
            rows.append({"run_id": run_id, "model_size": model_size(model),
                         "covariates_used": used + ["day_of_week"], "source": "timestral",
                         "station_id": sid, "target_day": start + timedelta(days=h),
                         "target_hour": None, "horizon": h + 1,
                         **dict(zip(QUANTILE_COLUMNS, quantiles[i, h].astype(float)))})
    return pd.DataFrame(rows)


def forecast_frame(station_ids: list[int], start: date, horizon_days: int, with_events: bool,
                   model: str, run_id: str) -> pd.DataFrame:
    ctx_start = start - timedelta(days=CONTEXT_DAYS)
    end = start + timedelta(days=horizon_days - 1)
    params = {"stations": station_ids, "ctx_start": ctx_start, "start": start, "end": end}
    context = clickhouse.query_df(CONTEXT_SQL, params)
    covariates = clickhouse.query_df(COVARIATES_SQL, params)
    ctx, known, codes, used = build_tensors(context, covariates, station_ids, ctx_start, start,
                                            horizon_days, with_events)
    sql = CONTEXT_SQL.strip() + "\n" + COVARIATES_SQL.strip()
    quantiles = run_timestral(model, ctx, known, codes, horizon_days, sql)
    return to_rows(quantiles, station_ids, start, used, model, run_id)


def forecast_station_days(station_ids: list[str], start: date, horizon_days: int,
                          with_events: bool = True, model: str = "mistralai/Timestral-28M") -> str:
    """Runs Timestral, writes rows to ClickHouse `forecasts`, returns the run_id.

    With events, stations that have an event inside the horizon get a second, event-free forecast
    in the same run (`covariates_used` without event_flag), so the hourly split can isolate the
    extra event volume.
    """
    run_id = str(uuid.uuid4())
    ids = [int(s) for s in station_ids]
    args = {"stations": len(ids), "start": str(start), "horizon_days": horizon_days, "model": model}
    with span("forecast_station_days", input=args):
        client = get_langfuse()
        if client is not None:
            print("langfuse trace:", client.get_trace_url())
        frames = [forecast_frame(ids, start, horizon_days, with_events, model, run_id)]
        if with_events:
            end = start + timedelta(days=horizon_days - 1)
            found = clickhouse.query_df(EVENT_STATIONS_SQL, {"stations": ids, "start": start, "end": end})
            flagged = found["station_id"].tolist() if "station_id" in found else []  # empty result has no columns
            if flagged:
                frames.append(forecast_frame(flagged, start, horizon_days, False, model, run_id))
        clickhouse.insert_df("forecasts", pd.concat(frames, ignore_index=True))
    flush()
    return run_id


def anomaly_score(station_id: int, day: date, actual: float, run_id: str | None = None) -> dict:
    """Position of an actual value inside the stored Timestral quantiles (no SQL anomaly function exists).

    `level` is the interpolated quantile level of `actual` (0..1); outside q01-q99 is an anomaly.
    """
    where = "AND run_id = {run_id:String}" if run_id else ""
    df = clickhouse.query_df(
        "SELECT * FROM forecasts WHERE station_id = {s:UInt32} AND target_day = {d:Date} "
        f"AND isNull(target_hour) {where} "
        "ORDER BY has(covariates_used, 'event_flag') DESC, created_at DESC LIMIT 1", {"s": station_id, "d": day, "run_id": run_id or ""})
    if df.empty:
        return {"level": None, "is_anomaly": None}
    values = df.iloc[0][QUANTILE_COLUMNS].to_numpy(dtype=float)
    level = float(np.interp(actual, values, QUANTILE_LEVELS))
    return {"level": level, "is_anomaly": bool(actual < values[0] or actual > values[-1])}


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(prog="forecast", description="Forecast the venue stations and store the rows.")
    p.add_argument("--start", type=date.fromisoformat, default=date.today())
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--model", default="28M", help="5M, 28M, 123M or 209M")
    args = p.parse_args()
    venues = clickhouse.query_df("SELECT DISTINCT toString(station_id) AS station_id FROM venue_stations")
    print("run_id", forecast_station_days(venues["station_id"].tolist(), args.start, args.days, model=args.model))
