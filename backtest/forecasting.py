"""Batched Timestral call shared by the backtest and the holdout CLI (daily series)."""
import numpy as np

from common.tracing import span

BATCH = 64


def forecast_batch(forecaster, ctx: np.ndarray, horizon: int, known: np.ndarray | None,
                   codes: np.ndarray | None, info: dict) -> np.ndarray:
    """Quantiles (B, H, 21) for a (B, T) context, in batches. known/codes cover context + horizon."""
    out = []
    for i in range(0, len(ctx), BATCH):
        part = slice(i, i + BATCH)
        kwargs = {}
        if known is not None:
            kwargs["known_covariates"] = known[part]
        if codes is not None:
            kwargs["categorical_known_covariates"] = codes[part]
        call = {**info, "batch": int(ctx[part].shape[0]), "context_length": int(ctx.shape[-1]),
                "horizon": horizon}
        with span("timestral_forecast", input=call):
            result = forecaster.forecast(ctx[part], prediction_length=horizon, **kwargs)
        out.append(result.quantiles[:, 0].numpy())
    return np.concatenate(out)
