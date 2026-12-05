"""Forecast accuracy metrics shared by the backtest and the holdout CLI."""
import numpy as np
import pandas as pd

LEVELS = (0.01, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5,
          0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.99)
QUANTILE_COLUMNS = [f"q{round(level * 100):02d}" for level in LEVELS]
SUBSETS = ("all", "event_days", "normal_days")


def pinball(actual: np.ndarray, quantiles: np.ndarray) -> float:
    """Mean pinball loss over the 21 quantile levels. quantiles has shape (n, 21)."""
    levels = np.asarray(LEVELS)[None, :]
    diff = actual[:, None] - quantiles
    return float(np.mean(np.maximum(levels * diff, (levels - 1) * diff)))


def score(frame: pd.DataFrame) -> dict:
    """MAE, MAPE, q10-q90 and q05-q95 coverage, pinball for rows with `actual` and q01..q99.

    A point-forecast-only variant (seasonal naive) only has q50: interval metrics are NaN.
    """
    frame = frame.dropna(subset=["actual", "q50"])
    if frame.empty:
        return {"n": 0, "mae": np.nan, "mape": np.nan, "wape": np.nan, "cov80": np.nan, "cov90": np.nan, "pinball": np.nan}
    actual = frame["actual"].to_numpy(dtype=float)
    error = np.abs(actual - frame["q50"].to_numpy(dtype=float))
    positive = actual > 0
    out = {"n": len(frame), "mae": float(error.mean()),
           "mape": float((error[positive] / actual[positive]).mean() * 100) if positive.any() else np.nan,
           "wape": float(error.sum() / actual.sum() * 100) if actual.sum() > 0 else np.nan}
    if frame[QUANTILE_COLUMNS].notna().all().all():
        q = frame[QUANTILE_COLUMNS]
        out["cov80"] = float(((actual >= q["q10"]) & (actual <= q["q90"])).mean() * 100)
        out["cov90"] = float(((actual >= q["q05"]) & (actual <= q["q95"])).mean() * 100)
        out["pinball"] = pinball(actual, q.to_numpy(dtype=float))
    else:
        out.update(cov80=np.nan, cov90=np.nan, pinball=np.nan)
    return out


def subset_rows(frame: pd.DataFrame, subset: str) -> pd.DataFrame:
    if subset == "event_days":
        return frame[frame["event_day"] == 1]
    if subset == "normal_days":
        return frame[frame["event_day"] == 0]
    return frame


def score_table(results: pd.DataFrame) -> pd.DataFrame:
    """One row per (variant, subset) where subset is all days, event days or normal days."""
    rows = [{"variant": variant, "subset": subset, **score(subset_rows(group, subset))}
            for variant, group in results.groupby("variant", sort=False) for subset in SUBSETS]
    return pd.DataFrame(rows)
