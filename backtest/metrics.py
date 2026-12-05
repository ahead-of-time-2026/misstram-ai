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
    """One row of metrics per value of `group`."""
    return pd.DataFrame({key: score(rows) for key, rows in frame.groupby(group)}).T
