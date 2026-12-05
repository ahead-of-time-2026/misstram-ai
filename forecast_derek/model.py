"""Timestral on CPU: daily series in, 21 quantile levels out (0.01, 0.05, 0.10 … 0.90, 0.95, 0.99)."""

from __future__ import annotations

import time
from functools import lru_cache

import numpy as np
from langfuse import get_client, observe


@lru_cache(maxsize=2)
def load_forecaster(model_id: str):
    """Load a checkpoint once per process: local Hugging Face cache first, download otherwise."""
    from timestral import TimestralForecaster  # imported lazily: pulls in torch

    try:
        return TimestralForecaster.from_pretrained(model_id, local_files_only=True)
    except Exception:
        return TimestralForecaster.from_pretrained(model_id)


def model_size(model_id: str) -> str:
    """'mistralai/Timestral-28M' -> '28M'."""
    return model_id.rsplit("-", 1)[-1]


@observe(name="timestral.forecast", as_type="tool", capture_input=False, capture_output=False)
def predict(
    context: np.ndarray,
    horizon: int,
    model_id: str,
    known: np.ndarray | None = None,
    categorical_known: np.ndarray | None = None,
) -> tuple[np.ndarray, list[str]]:
    """Forecast `horizon` steps after each series.

    context: (B, T) daily values, NaN = missing.
    known: (B, C, T + horizon) numeric covariates known in advance (0/1 indicators work well).
    categorical_known: (B, C, T + horizon) category codes known in advance (e.g. day of week).
    Returns quantiles shaped (B, horizon, 21) and their column names (q01 … q99).
    """
    started = time.perf_counter()
    forecast = load_forecaster(model_id).forecast(
        context.astype(np.float32),
        prediction_length=horizon,
        known_covariates=None if known is None else known.astype(np.float32),
        categorical_known_covariates=None if categorical_known is None else categorical_known.astype(np.float32),
    )
    quantiles = forecast.quantiles[:, 0, :, :].cpu().numpy()  # (B, V=1, H, Q) -> (B, H, Q)
    levels = np.asarray(forecast.quantile_levels, dtype=float)
    columns = [f"q{round(level * 100):02d}" for level in levels]
    get_client().update_current_span(
        input={
            "model": model_id,
            "series": int(context.shape[0]),
            "context_steps": int(context.shape[1]),
            "horizon_steps": int(horizon),
            "known_covariates": 0 if known is None else int(known.shape[1]),
            "categorical_covariates": 0 if categorical_known is None else int(categorical_known.shape[1]),
        },
        output={"quantile_levels": levels.round(2).tolist(), "q50_last_step": quantiles[:, -1, columns.index("q50")].round(0).tolist()},
        metadata={"seconds": round(time.perf_counter() - started, 2), "device": "cpu"},
    )
    return quantiles, columns
