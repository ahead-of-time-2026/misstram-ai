"""forecast/service.py tensors and anomaly score, backtest/metrics.py."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from backtest import metrics
from forecast import service

CTX_START = date(2026, 1, 1)
START = date(2026, 1, 5)  # 4 context days
HORIZON = 3


def _inputs(weather_on_horizon=True):
    ctx = pd.DataFrame({"station_id": [1, 1, 1, 1, 2, 2],
                        "day": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04",
                                               "2026-01-01", "2026-01-04"]),
                        "entries": [10, 20, 30, 40, 5, 6]})
    days = pd.date_range(CTX_START, START + pd.Timedelta(days=HORIZON - 1))
    rows = []
    for sid in (1, 2):
        for k, d in enumerate(days):
            rain = float(k) if (weather_on_horizon or d < pd.Timestamp(START)) else np.nan
            rows.append({"station_id": sid, "day": d, "event_flag": 1 if k == 5 else 0, "event_size": 100 * k,
                         "rain_mm": rain, "temp_max": 10.0 + sid, "bank_holiday": 0, "school_holiday": 1,
                         "strike_day": 0})
    return ctx, pd.DataFrame(rows)


def test_build_tensors_shapes_and_order():
    ctx, cov = _inputs()
    c, known, codes, used = service.build_tensors(ctx, cov, [1, 2], CTX_START, START, HORIZON, True)
    assert used == service.KNOWN_COVARIATES
    assert c.shape == (2, 4)
    assert known.shape == (2, 7, 7)
    assert codes.shape == (2, 1, 7)
    assert c[0].tolist() == [10, 20, 30, 40]
    assert np.isnan(c[1][1]) and np.isnan(c[1][2])  # missing context days stay NaN
    # covariate channel order follows KNOWN_COVARIATES
    assert known[0, 0].tolist() == [0, 0, 0, 0, 0, 1, 0]            # event_flag
    assert known[0, 1, 5] == 500                                     # event_size
    assert known[1, 3].tolist() == [12.0] * 7                        # temp_max of station 2
    assert known[0, 5].tolist() == [1.0] * 7                         # school_holiday
    # day of week codes: 2026-01-01 is a Thursday
    assert codes[0, 0].tolist() == [3, 4, 5, 6, 0, 1, 2]


def test_build_tensors_without_events_drops_event_channels():
    ctx, cov = _inputs()
    _, known, _, used = service.build_tensors(ctx, cov, [1], CTX_START, START, HORIZON, False)
    assert used == ["rain_mm", "temp_max", "bank_holiday", "school_holiday", "strike_day"]
    assert known.shape == (1, 5, 7)


def test_build_tensors_missing_weather_filled_with_context_median():
    ctx, cov = _inputs(weather_on_horizon=False)
    _, known, _, used = service.build_tensors(ctx, cov, [1], CTX_START, START, HORIZON, True)
    rain = known[0, used.index("rain_mm")]
    assert rain[:4].tolist() == [0, 1, 2, 3]
    assert rain[4:].tolist() == [1.5] * 3  # median of 0,1,2,3
    assert not np.isnan(known).any()


def test_build_tensors_no_weather_at_all_fills_zero():
    ctx, cov = _inputs()
    cov["rain_mm"] = np.nan
    _, known, _, used = service.build_tensors(ctx, cov, [1], CTX_START, START, HORIZON, True)
    assert known[0, used.index("rain_mm")].tolist() == [0.0] * 7


def test_build_tensors_missing_station_covariates_is_zero_not_crash():
    ctx, cov = _inputs()
    _, known, _, _ = service.build_tensors(ctx, cov[cov.station_id == 1], [1, 2], CTX_START, START, HORIZON, True)
    assert not np.isnan(known).any()


def test_repo_id_and_model_size():
    assert service.repo_id("28M") == "mistralai/Timestral-28M"
    assert service.repo_id("Timestral-28M") == "mistralai/Timestral-28M"
    assert service.repo_id("org/Custom-1B") == "org/Custom-1B"
    assert service.model_size("mistralai/Timestral-28M") == "28M"


class FakeForecaster:
    def __init__(self):
        self.calls = []

    def forecast(self, ctx, prediction_length, known_covariates, categorical_known_covariates):
        self.calls.append((ctx.shape, prediction_length, known_covariates.shape, categorical_known_covariates.shape))
        import torch

        b = ctx.shape[0]
        base = torch.arange(21, dtype=torch.float32) + 1
        q = base.repeat(b, 1, prediction_length, 1).reshape(b, 1, prediction_length, 21)

        class R:
            quantiles = q
        return R()


def test_run_timestral_with_fake_model_and_to_rows(monkeypatch):
    fake = FakeForecaster()
    monkeypatch.setattr(service, "load_forecaster", lambda model: fake)
    ctx, cov = _inputs()
    c, known, codes, used = service.build_tensors(ctx, cov, [1, 2], CTX_START, START, HORIZON, True)
    q = service.run_timestral("28M", c, known, codes, HORIZON, "SELECT 1")
    assert q.shape == (2, HORIZON, 21)
    assert fake.calls == [((2, 4), HORIZON, (2, 7, 7), (2, 1, 7))]
    rows = service.to_rows(q, [1, 2], START, used, "28M", "run-1")
    assert len(rows) == 2 * HORIZON
    first = rows.iloc[0]
    assert first.run_id == "run-1" and first.model_size == "28M" and first.horizon == 1
    assert first.covariates_used[-1] == "day_of_week" and first.source == "timestral"
    assert rows[service.QUANTILE_COLUMNS].iloc[0].tolist() == list(range(1, 22))
    assert rows["target_day"].tolist()[:3] == [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)]


def _forecast_row(values):
    return pd.DataFrame([dict(zip(service.QUANTILE_COLUMNS, values))])


@pytest.fixture
def forecast_values(monkeypatch):
    values = np.linspace(100, 300, 21)  # q01=100 ... q99=300, q50=200
    seen = {}

    def query_df(sql, params):
        seen.update(sql=sql, params=params)
        return _forecast_row(values)

    monkeypatch.setattr(service.clickhouse, "query_df", query_df)
    return values, seen


def test_anomaly_score_inside_band(forecast_values):
    out = service.anomaly_score(1, date(2026, 1, 5), 200.0)
    assert out["level"] == pytest.approx(0.5)
    assert out["is_anomaly"] is False


def test_anomaly_score_interpolates(forecast_values):
    values, _ = forecast_values
    mid = (values[10] + values[11]) / 2
    assert service.anomaly_score(1, date(2026, 1, 5), mid)["level"] == pytest.approx(0.525)


def test_anomaly_score_outside_band_is_anomaly_and_level_clamped(forecast_values):
    low = service.anomaly_score(1, date(2026, 1, 5), 50.0)
    high = service.anomaly_score(1, date(2026, 1, 5), 900.0)
    assert (low["level"], low["is_anomaly"]) == (0.01, True)
    assert (high["level"], high["is_anomaly"]) == (0.99, True)


def test_anomaly_score_edges_not_anomalous(forecast_values):
    assert service.anomaly_score(1, date(2026, 1, 5), 100.0)["is_anomaly"] is False
    assert service.anomaly_score(1, date(2026, 1, 5), 300.0)["is_anomaly"] is False


def test_anomaly_score_run_filter_and_no_forecast(forecast_values, monkeypatch):
    _, seen = forecast_values
    service.anomaly_score(1, date(2026, 1, 5), 1.0, run_id="r9")
    assert "run_id = {run_id:String}" in seen["sql"] and seen["params"]["run_id"] == "r9"
    monkeypatch.setattr(service.clickhouse, "query_df", lambda s, p: pd.DataFrame())
    assert service.anomaly_score(1, date(2026, 1, 5), 1.0) == {"level": None, "is_anomaly": None}


# ---- backtest/metrics.py, hand-computed ----

def test_pinball_hand_computed():
    levels = np.asarray(metrics.LEVELS)
    # prediction 0 for every level, actual 10: loss = mean(levels * 10)
    q = np.zeros((1, 21))
    assert metrics.pinball(np.array([10.0]), q) == pytest.approx(levels.mean() * 10)
    # actual below prediction (diff = -10): loss = mean((1 - levels) * 10)
    assert metrics.pinball(np.array([-10.0]), q) == pytest.approx((1 - levels).mean() * 10)
    # perfect forecast
    assert metrics.pinball(np.array([5.0]), np.full((1, 21), 5.0)) == 0.0


def _frame(actual, q50, spread=None):
    f = pd.DataFrame({"actual": actual, "q50": q50})
    if spread is not None:
        for level, col in zip(metrics.LEVELS, metrics.QUANTILE_COLUMNS):
            f[col] = f["q50"] + spread * (level - 0.5)
    return f


def _point_frame(actual, q50):
    """Seasonal-naive shape as built by backtest.run: q50 only, other quantile columns NaN."""
    f = _frame(actual, q50)
    for col in metrics.QUANTILE_COLUMNS:
        if col not in f:
            f[col] = np.nan
    return f


def test_score_point_metrics():
    out = metrics.score(_point_frame([100.0, 200.0, 0.0], [110.0, 150.0, 5.0]))
    # errors 10, 50, 5
    assert out["n"] == 3
    assert out["mae"] == pytest.approx(65 / 3)
    assert out["mape"] == pytest.approx((10 / 100 + 50 / 200) / 2 * 100)  # zero actuals excluded
    assert out["wape"] == pytest.approx(65 / 300 * 100)
    assert np.isnan(out["cov80"]) and np.isnan(out["pinball"])  # q50-only -> no interval metrics


def test_score_coverage_and_pinball():
    # spread 100: q10 = q50 - 40, q90 = q50 + 40, q05 = q50 - 45, q95 = q50 + 45
    f = _frame([100.0, 140.0, 150.0, 160.0], [100.0, 100.0, 100.0, 100.0], spread=100)
    out = metrics.score(f)
    # inside q10-q90 (60..140): 100, 140 -> 2/4 ; inside q05-q95 (55..145): 100, 140 -> 2/4
    assert out["cov80"] == 50.0
    assert out["cov90"] == 50.0
    assert out["pinball"] == pytest.approx(metrics.pinball(f["actual"].to_numpy(), f[metrics.QUANTILE_COLUMNS].to_numpy()))
    exact = _frame([100.0], [100.0], spread=0)
    assert metrics.score(exact)["pinball"] == 0.0
    assert metrics.score(exact)["cov80"] == 100.0


def test_score_empty_and_zero_actuals():
    assert metrics.score(pd.DataFrame({"actual": [], "q50": []}))["n"] == 0
    out = metrics.score(_point_frame([0.0, 0.0], [1.0, 2.0]))
    assert np.isnan(out["wape"]) and np.isnan(out["mape"]) and out["mae"] == 1.5


def test_score_table_subsets():
    r = _point_frame([100.0, 200.0], [90.0, 200.0])
    r["variant"] = "v"
    r["event_day"] = [1, 0]
    t = metrics.score_table(r).set_index("subset")
    assert t.loc["all", "n"] == 2 and t.loc["event_days", "mae"] == 10 and t.loc["normal_days", "mae"] == 0


@pytest.mark.xfail(reason="BUG: score() docstring promises NaN interval metrics for a q50-only frame, "
                          "but frame[QUANTILE_COLUMNS] raises KeyError when the columns are absent", raises=KeyError)
def test_score_q50_only_frame_without_quantile_columns():
    out = metrics.score(_frame([100.0], [90.0]))
    assert out["mae"] == 10 and np.isnan(out["pinball"])
