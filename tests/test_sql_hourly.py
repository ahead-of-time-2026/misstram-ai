"""sql/003_hourly.sql (hourly_forecast view) executed on chdb."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from forecast import service

DAY = date(2026, 12, 7)  # Monday, term time -> JOHV
QCOLS = service.QUANTILE_COLUMNS
LEVELS = np.asarray(service.QUANTILE_LEVELS)


def add_forecast(ch, station, q50, covs, run="r1", day=DAY):
    """Daily forecast row whose quantiles scale with q50 (q_k = q50 * (0.5 + level))."""
    row = {"run_id": run, "model_size": "28M", "covariates_used": covs, "source": "timestral",
           "station_id": station, "target_day": day, "target_hour": None, "horizon": 1}
    row.update({c: float(q50 * (0.5 + lv)) if q50 else 0.0 for c, lv in zip(QCOLS, LEVELS)})
    ch.insert_df("forecasts", pd.DataFrame([row]))


def add_profile(ch, station, day_type="JOHV", shares=None):
    shares = shares if shares is not None else [1 / 24] * 24
    ch.insert_df("hourly_profile", pd.DataFrame({"station_id": station, "quarter": "2026Q3",
                                                 "day_type": day_type, "hour": range(24), "share": shares}))


def add_calendar(ch, day=DAY, bank=0, school=0):
    ch.command(f"INSERT INTO calendar_daily (day, bank_holiday, school_holiday, day_of_week, strike) "
               f"VALUES ('{day}', {bank}, {school}, {day.weekday()}, 0)")


def hourly(ch, station, col="q50"):
    df = ch.query_df(f"SELECT hour, {col} AS v FROM hourly_forecast WHERE station_id = {station} ORDER BY hour")
    return df["v"].to_numpy()


def test_hourly_sums_to_daily_with_event_free_row(ch_views):
    add_calendar(ch_views)
    add_profile(ch_views, 1)
    add_forecast(ch_views, 1, 1000, ["event_flag", "rain_mm", "day_of_week"])
    add_forecast(ch_views, 1, 800, ["rain_mm", "day_of_week"])  # event-free
    h = hourly(ch_views, 1)
    assert len(h) == 24
    # no event hours at this station: the event-free median is the base, split by share
    assert h.sum() == pytest.approx(800 * 1.0, rel=1e-4)
    assert h == pytest.approx([800 / 24] * 24, rel=1e-4)


def test_no_zero_hours_without_event_free_row(ch_views):
    """Regression: a station-day with only the with-event row must fall back to it, not to defaults (0)."""
    add_calendar(ch_views)
    add_profile(ch_views, 2)
    add_forecast(ch_views, 2, 1200, ["event_flag", "day_of_week"])
    for col in ("q10", "q50", "q90"):
        h = hourly(ch_views, 2, col)
        assert len(h) == 24 and (h > 0).all()
    assert hourly(ch_views, 2).sum() == pytest.approx(1200, rel=1e-4)
    assert hourly(ch_views, 2, "q01").sum() == pytest.approx(1200 * 0.51, rel=1e-4)


def test_event_extra_spread_over_two_hours_before_and_after(ch_views):
    c = ch_views
    add_calendar(c)
    add_profile(c, 3)
    add_forecast(c, 3, 1200, ["event_flag", "day_of_week"])
    add_forecast(c, 3, 1000, ["day_of_week"])
    c.command("INSERT INTO venue_stations VALUES ('Arena', 3)")
    c.command("INSERT INTO events_upcoming (event_id, venue, title, start_ts, end_ts, size, station_ids, source) "
              f"VALUES ('e', 'Arena', 'Show', '{DAY} 19:00:00', '{DAY} 21:00:00', 0, [], 's')")
    h = hourly(c, 3)
    base = 1000 / 24
    extra_hours = [17, 18, 21, 22]
    for hr in range(24):
        expected = base + (50 if hr in extra_hours else 0)  # (1200 - 1000) / 4 hours
        assert h[hr] == pytest.approx(expected, rel=1e-4), hr
    assert h.sum() == pytest.approx(1200, rel=1e-4)  # equals the with-event daily forecast


def test_q50_zero_ratio_guard(ch_views):
    add_calendar(ch_views)
    add_profile(ch_views, 4)
    add_forecast(ch_views, 4, 0, ["event_flag", "day_of_week"])
    df = ch_views.query_df("SELECT ratio_q10, ratio_q50, ratio_q90, normal_q50 FROM hourly_forecast WHERE station_id = 4")
    assert (df["normal_q50"] == 0).all()
    assert (df[["ratio_q10", "ratio_q50", "ratio_q90"]] == 1).all().all()


def test_ratio_to_normal(ch_views):
    add_calendar(ch_views)
    add_profile(ch_views, 5)
    add_forecast(ch_views, 5, 2400, ["event_flag", "day_of_week"])
    df = ch_views.query_df("SELECT ratio_q10, ratio_q50, ratio_q90 FROM hourly_forecast WHERE station_id = 5 AND hour = 3")
    # no extra: q = base * share, normal = q50 * share, ratio = q / q50 of the daily forecast
    assert df.iloc[0].tolist() == pytest.approx([0.6 / 1.0, 1.0, 1.4 / 1.0], rel=1e-4)


def test_station_without_profile_uses_average_profile(ch_views):
    c = ch_views
    add_calendar(c)
    add_profile(c, 6)
    add_profile(c, 7, shares=[0] * 12 + [1 / 12] * 12)
    add_forecast(c, 8, 2400, ["event_flag", "day_of_week"])
    h = hourly(c, 8)
    expected = [2400 * (1 / 24 + (0 if hr < 12 else 1 / 12)) / 2 for hr in range(24)]
    assert h == pytest.approx(expected, rel=1e-4)
    assert h.sum() == pytest.approx(2400, rel=1e-4)


@pytest.mark.parametrize("bank,school,dow_day,day_type", [
    (0, 0, date(2026, 12, 7), "JOHV"),
    (0, 1, date(2026, 12, 7), "JOVS"),
    (0, 0, date(2026, 12, 12), "SAHV"),
    (0, 1, date(2026, 12, 12), "SAVS"),
    (0, 0, date(2026, 12, 13), "DIJFP"),
    (1, 0, date(2026, 12, 8), "DIJFP"),
])
def test_day_types_pick_matching_profile(ch_views, bank, school, dow_day, day_type):
    c = ch_views
    add_calendar(c, dow_day, bank, school)
    for dt in ("JOHV", "JOVS", "SAHV", "SAVS", "DIJFP"):
        # the expected day type puts everything in hour 9, others in hour 10
        shares = [0] * 24
        shares[9 if dt == day_type else 10] = 1.0
        add_profile(c, 9, dt, shares)
    add_forecast(c, 9, 100, ["event_flag", "day_of_week"], day=dow_day)
    h = hourly(c, 9)
    assert h[9] == pytest.approx(100, rel=1e-4) and h.sum() == pytest.approx(100, rel=1e-4)


def test_latest_quarter_profile_wins(ch_views):
    c = ch_views
    add_calendar(c)
    old = pd.DataFrame({"station_id": 10, "quarter": "2025Q1", "day_type": "JOHV", "hour": range(24),
                        "share": [1.0] + [0.0] * 23})
    c.insert_df("hourly_profile", old)
    add_profile(c, 10)  # 2026Q3
    add_forecast(c, 10, 240, ["event_flag", "day_of_week"])
    assert hourly(c, 10) == pytest.approx([10.0] * 24, rel=1e-4)
