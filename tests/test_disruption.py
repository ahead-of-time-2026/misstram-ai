"""forecast/disruption.py and sql/004_redistribution.sql executed on chdb."""
import json
from datetime import date

import pandas as pd
import pytest

from forecast import disruption, service

DAY = date(2026, 12, 7)
QCOLS = service.QUANTILE_COLUMNS

# lat/lon near Paris: ~0.0027 deg of latitude is about 300 m
STATIONS = [
    # id, name, lat, lon, lines
    (10, "Alpha", 48.8500, 2.3500, ["METRO 9"]),                 # closed, single line
    (11, "Bravo", 48.8700, 2.3500, ["METRO 9", "METRO 1"]),      # closed, interchange
    (12, "Charlie", 48.8527, 2.3500, ["METRO 1"]),               # ~300 m from Alpha
    (13, "Delta", 48.8500, 2.3550, ["RER A"]),                   # ~365 m from Alpha
    (14, "Echo", 48.9500, 2.3500, ["METRO 1"]),                  # far away
]
FOXTROT = (15, "Foxtrot", 48.8527, 2.3530, ["METRO 9"])        # single-line METRO 9, next to Alpha
Q50 = {10: 100.0, 11: 200.0, 12: 300.0, 13: 100.0, 14: 500.0}


@pytest.fixture
def scenario(ch_views):
    c = ch_views
    c.insert_df("stations", pd.DataFrame(STATIONS, columns=["station_id", "name", "lat", "lon", "lines"]))
    rows = []
    for sid, q50 in Q50.items():
        for hour in (8, 9):
            row = {"run_id": "r1", "model_size": "28M", "covariates_used": ["rain_mm", "day_of_week"],
                   "source": "timestral", "station_id": sid, "target_day": DAY, "target_hour": hour,
                   "horizon": 1}
            row.update({col: q50 * (1 + (i - 10) / 100) for i, col in enumerate(QCOLS)})  # distinct per level
            rows.append(row)
    c.insert_df("forecasts", pd.DataFrame(rows))
    return c


def by_station(df, hour=8, col="q50"):
    sub = df[df["target_hour"] == hour]
    return dict(zip(sub["station_id"], sub[col]))


def test_line_label_bare_number_becomes_metro(scenario):
    assert disruption._line_label(scenario, "9") == "METRO 9"
    assert disruption._line_label(scenario, " 9 ") == "METRO 9"
    assert disruption._line_label(scenario, "METRO 1") == "METRO 1"
    assert disruption._line_label(scenario, "RER A") == "RER A"
    with pytest.raises(ValueError):
        disruption._line_label(scenario, "42")


def test_station_id_accepts_id_name_or_zero(scenario):
    assert disruption._station_id(scenario, None) == 0
    assert disruption._station_id(scenario, "0") == 0
    assert disruption._station_id(scenario, "12") == 12
    assert disruption._station_id(scenario, "charlie") == 12
    with pytest.raises(ValueError):
        disruption._station_id(scenario, "Nowhere")


def test_closed_single_line_station_goes_to_zero_and_interchange_unchanged(scenario):
    out = disruption.apply_disruption("r1", {"line": "9", "from_station": 0, "to_station": 0}, client=scenario)
    q50 = by_station(out)
    assert q50[10] == 0
    assert (out[out["station_id"] == 10][QCOLS] == 0).all().all()
    assert 11 not in q50   # interchange keeps its Timestral forecast (not repeated)
    assert 14 not in q50   # far station untouched
    assert set(out["source"]) == {"disruption"}
    assert set(out["run_id"]) == {"r1"}


def test_receivers_get_volume_pro_rata_of_q50_within_radius(scenario):
    out = disruption.apply_disruption("r1", {"line": "9", "from_station": 0, "to_station": 0}, radius_m=600, client=scenario)
    q50 = by_station(out)
    # Alpha's 100 entries split 300:100 between Charlie (METRO 1) and Delta (RER A)
    assert q50[12] == pytest.approx(300 + 75, rel=1e-4)
    assert q50[13] == pytest.approx(100 + 25, rel=1e-4)
    # volume is conserved
    assert (q50[12] - 300) + (q50[13] - 100) == pytest.approx(Q50[10], rel=1e-4)
    # every quantile level moves, level by level
    row = out[(out.station_id == 12) & (out.target_hour == 9)].iloc[0]
    assert row["q05"] == pytest.approx(300 * 0.91 + 0.75 * 100 * 0.91, rel=1e-4)
    # the second hour is handled independently
    assert by_station(out, hour=9)[12] == pytest.approx(375, rel=1e-4)


def test_radius_limits_receivers(scenario):
    out = disruption.apply_disruption("r1", {"line": "9", "from_station": 0, "to_station": 0}, radius_m=320, client=scenario)
    q50 = by_station(out)
    assert q50[12] == pytest.approx(400, rel=1e-4)  # Delta (365 m) is out of range: Charlie gets all
    assert 13 not in q50


def test_redirected_travelers_report_and_agent_output(scenario):
    out = disruption.apply_disruption("r1", {"line": "9", "from_station": 0, "to_station": 0}, client=scenario)
    red = out.attrs["redirected"].set_index(["station_id", "target_hour"])
    assert red.loc[(12, 8), "redirected_q50"] == pytest.approx(75, rel=1e-4)
    assert red.loc[(13, 8), "redirected_q50"] == pytest.approx(25, rel=1e-4)
    assert red.loc[(12, 8), "from_stations"] == [10]
    assert 11 not in red.index.get_level_values(0)  # same-station transfers are not redirected travelers
    payload = json.loads(scenario.rows("SELECT payload FROM agent_outputs WHERE agent = 'disruption'")[0][0])
    assert payload["disruption"]["line"] == "METRO 9"
    assert payload["band"] == ["q05", "q95"]
    # adjusted rows were written back to forecasts with source = disruption
    n = scenario.rows("SELECT count() FROM forecasts WHERE source = 'disruption'")[0][0]
    assert n == len(out)


def test_segment_between_stations_only_closes_that_bounding_box(scenario):
    scenario.insert_df("stations", pd.DataFrame([FOXTROT], columns=["station_id", "name", "lat", "lon", "lines"]))
    rows = scenario.query_df("SELECT * FROM forecasts WHERE station_id = 10").drop(columns=["created_at"])
    rows["station_id"] = 15
    scenario.insert_df("forecasts", rows)
    # segment Alpha -> Foxtrot: Bravo (north, outside the box) stays open
    out = disruption.apply_disruption("r1", {"line": "9", "from_station": "Alpha", "to_station": 15}, client=scenario)
    q50 = by_station(out)
    assert q50[10] == 0 and q50[15] == 0
    assert 11 not in q50
    flows = scenario.query_df(
        "SELECT * FROM redistribution_flows(run_id = 'r1', line = 'METRO 9', from_station = 10, to_station = 15, radius_m = 600)")
    assert set(flows["src"]) == {10, 15}
    # closed stations do not receive from each other
    assert set(flows["dst"]) == {12, 13}


def test_redirected_travelers_empty_frame():
    out = disruption.redirected_travelers(pd.DataFrame())
    assert out.empty and "redirected_q50" in out.columns


def test_unknown_run_returns_nothing(scenario):
    out = disruption.apply_disruption("nope", {"line": "9", "from_station": 0, "to_station": 0}, client=scenario)
    assert out.empty and out.attrs["redirected"].empty
