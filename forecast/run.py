"""Run Timestral for a set of stations and days, and store the result in ClickHouse `forecasts`."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from . import db
from .config import TIMESTRAL_MODEL
from .covariates import calendar_covariates, event_flags
from .data import load_daily
from .model import model_size, predict
from .stations import STATION_NAMES

CONTEXT_START = pd.Timestamp("2022-01-01")  # leave out the 2020–2021 Covid years
FORECAST_COLUMNS = [
    "run_id", "created_at", "purpose", "model", "model_size", "covariates_used",
    "station_id", "station_name", "origin_day", "target_day", "horizon", "normal_entries",
    "q01", "q05", "q10", "q15", "q20", "q25", "q30", "q35", "q40", "q45", "q50",
    "q55", "q60", "q65", "q70", "q75", "q80", "q85", "q90", "q95", "q99",
]  # fmt: skip


def forecast_frame(
    station_ids: list[str],
    start: date,
    horizon_days: int,
    with_events: bool = True,
    with_calendar: bool = True,
    model: str = TIMESTRAL_MODEL,
    history: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Forecast daily entries for `start` … `start + horizon_days - 1`, one row per station and day.

    The model only sees observed days before `start`; the origin is the last of them. IDFM publishes with a
    delay, so when the data stops before `start - 1` the gap is forecast too and dropped from the result.
    `history` (days × stations, as returned by `load_daily`) can be passed in to avoid reloading it.
    """
    station_ids = list(station_ids)
    history = load_daily(station_ids) if history is None else history[station_ids]
    start_ts = pd.Timestamp(start)
    context = history.loc[(history.index >= CONTEXT_START) & (history.index < start_ts)]
    context = context.loc[: context.dropna(how="all").index.max()]  # no trailing empty days
    origin = context.index.max()
    total_horizon = (start_ts - origin).days + horizon_days - 1
    all_days = pd.date_range(context.index.min(), origin + pd.Timedelta(days=total_horizon), freq="D")

    n_series = len(station_ids)
    covariates_used: list[str] = []
    known_rows: list[np.ndarray] = []  # each (B, T + H)
    categorical_rows: list[np.ndarray] = []
    if with_calendar:
        calendar = calendar_covariates(all_days)
        categorical_rows.append(np.tile(calendar["day_of_week"].to_numpy(), (n_series, 1)))
        covariates_used.append("day_of_week")
        for name in ("bank_holiday", "school_holiday"):
            if calendar[name].notna().all():  # only when known for every day
                known_rows.append(np.tile(calendar[name].to_numpy(), (n_series, 1)))
                covariates_used.append(name)
    if with_events:
        flags = event_flags(station_ids, all_days)
        if flags is not None:
            known_rows.append(flags.to_numpy().T)
            covariates_used.append("event_flag")

    quantiles, columns = predict(
        context.to_numpy().T,  # (B, T)
        total_horizon,
        model,
        known=np.stack(known_rows, axis=1) if known_rows else None,
        categorical_known=np.stack(categorical_rows, axis=1) if categorical_rows else None,
    )

    target_days = pd.date_range(start_ts, periods=horizon_days, freq="D")
    created_at = datetime.now(timezone.utc)
    frames = []
    for b, station_id in enumerate(station_ids):
        frame = pd.DataFrame(quantiles[b, -horizon_days:, :], columns=columns)
        frame.insert(0, "station_id", station_id)
        frame.insert(1, "station_name", STATION_NAMES.get(station_id, station_id))
        frame.insert(2, "target_day", target_days.date)
        frame["origin_day"] = origin.date()
        frame["horizon"] = (target_days - origin).days
        frame["normal_entries"] = normal_entries(context[station_id], target_days)
        frames.append(frame)

    result = pd.concat(frames, ignore_index=True)
    result["created_at"] = created_at
    result["model"] = model
    result["model_size"] = model_size(model)
    result["covariates_used"] = [covariates_used] * len(result)
    return result


def normal_entries(series: pd.Series, target_days: pd.DatetimeIndex) -> np.ndarray:
    """A 'normal day' reference: median of the last 8 observed same weekdays (for ratio_to_normal)."""
    observed = series.dropna()
    values = []
    for day in target_days:
        same_weekday = observed[observed.index.dayofweek == day.dayofweek].tail(8)
        values.append(float(same_weekday.median()) if len(same_weekday) else np.nan)
    return np.asarray(values)


def store_forecasts(frame: pd.DataFrame, run_id: str, purpose: str) -> None:
    """Append forecast rows to ClickHouse `forecasts` (created on first use from sql/forecasts.sql)."""
    if not db.configured():
        raise RuntimeError("ClickHouse is not configured: set CLICKHOUSE_HOST and friends in .env")
    db.run_sql_file("sql/forecasts.sql")
    rows = frame.assign(run_id=run_id, purpose=purpose)[FORECAST_COLUMNS]
    db.client().insert_df("forecasts", rows)


def forecast_station_days(
    station_ids: list[str],
    start: date,
    horizon_days: int,
    with_events: bool = True,
    model: str = TIMESTRAL_MODEL,
) -> str:
    """Runs Timestral, writes rows to ClickHouse `forecasts`, returns the run_id (contract in docs/contracts.md)."""
    run_id = str(uuid.uuid4())
    frame = forecast_frame(station_ids, start, horizon_days, with_events=with_events, model=model)
    store_forecasts(frame, run_id, purpose="live")
    return run_id
