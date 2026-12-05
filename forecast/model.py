"""Timestral on CPU: daily series in, 21 quantile levels out (0.01, 0.05, 0.10 … 0.90, 0.95, 0.99)."""

from __future__ import annotations

from functools import lru_cache

import numpy as np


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
    forecast = load_forecaster(model_id).forecast(
        context.astype(np.float32),
        prediction_length=horizon,
        known_covariates=None if known is None else known.astype(np.float32),
        categorical_known_covariates=None if categorical_known is None else categorical_known.astype(np.float32),
    )
    quantiles = forecast.quantiles[:, 0, :, :].cpu().numpy()  # (B, V=1, H, Q) -> (B, H, Q)
    levels = np.asarray(forecast.quantile_levels, dtype=float)
    columns = [f"q{round(level * 100):02d}" for level in levels]
    return quantiles, columns
