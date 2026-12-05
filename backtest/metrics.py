"""Error metrics for daily-entry forecasts."""

from __future__ import annotations

import numpy as np
import pandas as pd


def score(frame: pd.DataFrame) -> dict[str, float]:
    """Metrics for rows with `actual`, `q50` and, for Timestral rows, `q10` / `q90`.

    mae      mean absolute error of the median, in entries per day
    wape     sum of absolute errors / sum of actuals (a volume-weighted percentage error)
    coverage share of actuals inside q10–q90 (80% expected for a calibrated forecast)
    width    mean q90 − q10 relative to the actual (how wide the band is)
    """
    rows = frame.dropna(subset=["actual", "q50"])
    error = (rows["actual"] - rows["q50"]).abs()
    metrics = {
        "n": float(len(rows)),
        "mae": float(error.mean()),
        "wape": float(error.sum() / rows["actual"].sum()),
    }
    if "q10" in rows and rows["q10"].notna().all():
        inside = (rows["actual"] >= rows["q10"]) & (rows["actual"] <= rows["q90"])
        metrics["coverage"] = float(inside.mean())
        metrics["width"] = float(((rows["q90"] - rows["q10"]) / rows["actual"]).median())
    return metrics


def worst_misses(frame: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    """The station-days with the largest relative error of the median."""
    rows = frame.dropna(subset=["actual", "q50"]).copy()
    rows["error_pct"] = (rows["q50"] - rows["actual"]) / rows["actual"] * 100
    rows["outside_band"] = (rows["actual"] < rows["q10"]) | (rows["actual"] > rows["q90"])
    return rows.reindex(rows["error_pct"].abs().sort_values(ascending=False).index).head(n)


def summary_table(frame: pd.DataFrame, group: str = "variant") -> pd.DataFrame:
    """One row of metrics per value of `group`, plus skill_vs_naive = 1 − wape / seasonal-naive wape."""
    table = pd.DataFrame({key: score(rows) for key, rows in frame.groupby(group)}).T
    if "seasonal_naive" in table.index:
        table["skill_vs_naive"] = 1 - table["wape"] / table.loc["seasonal_naive", "wape"]
    return table


def long_scores(result: pd.DataFrame) -> pd.DataFrame:
    """Every metric as rows (variant, segment, metric, value), for ClickHouse `backtest_scores`.

    Segments: all days, event days and other days (when events are known), and each station.
    """
    segments = [("all", result)]
    if result["is_event_day"].any():
        segments += [("event_days", result[result["is_event_day"]]), ("other_days", result[~result["is_event_day"]])]
    segments += [(f"station:{station_id}", rows) for station_id, rows in result.groupby("station_id")]

    rows = []
    for segment, frame in segments:
        table = summary_table(frame)
        for variant, metrics in table.iterrows():
            for metric, value in metrics.dropna().items():
                rows.append({"variant": variant, "segment": segment, "metric": metric, "value": float(value)})
    return pd.DataFrame(rows)
