"""sources/calendar.py, weather.py and events.py with mocked HTTP."""
from datetime import date

import httpx
import pytest

from sources import calendar as cal
from sources import events, weather


class Resp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("unexpected network call")

    monkeypatch.setattr(httpx, "get", boom)
    cal.bank_holidays.cache_clear()
    cal.school_holiday_periods.cache_clear()
    yield
    cal.bank_holidays.cache_clear()
    cal.school_holiday_periods.cache_clear()


def fake_calendar_http(monkeypatch, calls=None):
    def get(url, params=None, timeout=None):
        if calls is not None:
            calls.append(url)
        if url.startswith("https://calendrier.api.gouv.fr"):
            year = url.rsplit("/", 1)[1].split(".")[0]
            return Resp({f"{year}-01-01": "1er janvier", f"{year}-12-25": "Noël"})
        return Resp({"results": [
            # Paris midnight expressed in UTC: winter +1h, summer +2h
            {"start_date": "2022-12-16T23:00:00+00:00", "end_date": "2023-01-02T23:00:00+00:00"},
            {"start_date": "2023-07-07T22:00:00+00:00", "end_date": "2023-09-03T22:00:00+00:00"},
        ]})

    monkeypatch.setattr(httpx, "get", get)


def test_bank_holidays_parsed_and_cached(monkeypatch):
    calls = []
    fake_calendar_http(monkeypatch, calls)
    assert cal.bank_holidays(2023) == frozenset({date(2023, 1, 1), date(2023, 12, 25)})
    cal.bank_holidays(2023)
    assert len(calls) == 1


def test_school_periods_converted_back_to_paris_dates(monkeypatch):
    fake_calendar_http(monkeypatch)
    assert cal.school_holiday_periods() == (
        (date(2022, 12, 17), date(2023, 1, 3)), (date(2023, 7, 8), date(2023, 9, 4)))


def test_is_school_holiday_end_is_first_day_back(monkeypatch):
    fake_calendar_http(monkeypatch)
    assert cal.is_school_holiday(date(2022, 12, 17))
    assert cal.is_school_holiday(date(2023, 1, 2))
    assert not cal.is_school_holiday(date(2023, 1, 3))
    assert not cal.is_school_holiday(date(2022, 12, 16))


def test_calendar_single_day(monkeypatch):
    fake_calendar_http(monkeypatch)
    assert cal.calendar(date(2023, 12, 25)) == {"bank_holiday": True, "school_holiday": False, "day_of_week": 0}


def test_calendar_frame(monkeypatch):
    fake_calendar_http(monkeypatch)
    df = cal.calendar_frame(2023, 2023)
    assert len(df) == 365
    assert list(df.columns) == ["day", "bank_holiday", "school_holiday", "day_of_week", "strike"]
    row = df.set_index("day")
    assert row.loc[date(2023, 1, 1), "bank_holiday"] == 1
    assert row.loc[date(2023, 1, 2), "school_holiday"] == 1
    assert row.loc[date(2023, 1, 3), "school_holiday"] == 0
    assert row.loc[date(2023, 8, 1), "school_holiday"] == 1
    assert row.loc[date(2023, 1, 1), "day_of_week"] == 6  # Sunday
    # strike column comes from data/strike_days.csv
    assert row.loc[date(2023, 1, 19), "strike"] == 1
    assert row.loc[date(2023, 1, 18), "strike"] == 0
    assert set(df["strike"].unique()) <= {0, 1}


def test_strike_dates_reads_csv(tmp_path, monkeypatch):
    csv = tmp_path / "s.csv"
    csv.write_text("date,scope\n2024-05-01,national\n2024-05-02,idf\n")
    monkeypatch.setattr(cal, "STRIKE_CSV", csv)
    assert cal.strike_dates() == {date(2024, 5, 1), date(2024, 5, 2)}


def test_real_strike_csv_is_valid():
    strikes = cal.strike_dates()
    assert strikes and all(isinstance(d, date) for d in strikes)


WEATHER = {"daily": {"time": ["2024-01-01", "2024-01-02", "2024-01-03"],
                     "precipitation_sum": [1.5, None, 0.0],
                     "temperature_2m_max": [8.0, 9.0, 10.0],
                     "temperature_2m_min": [2.0, 3.0, 4.0]}}


def test_weather_frame_and_is_forecast_flag():
    df = weather._to_frame(WEATHER, is_forecast=False)
    assert list(df.columns) == ["day", "rain_mm", "temp_max", "temp_min", "is_forecast"]
    assert df["day"].tolist() == [date(2024, 1, 1), date(2024, 1, 3)]  # null rain dropped
    assert df["is_forecast"].tolist() == [0, 0]
    assert weather._to_frame(WEATHER, True)["is_forecast"].tolist() == [1, 1]


def test_fetch_archive_and_forecast_params(monkeypatch):
    seen = []

    def get(url, params=None, timeout=None):
        seen.append((url, params))
        return Resp(WEATHER)

    monkeypatch.setattr(httpx, "get", get)
    arch = weather.fetch_archive(date(2024, 1, 1), date(2024, 1, 3))
    fc = weather.fetch_forecast(3)
    assert arch["is_forecast"].eq(0).all() and fc["is_forecast"].eq(1).all()
    assert seen[0][0] == weather.ARCHIVE_URL and seen[0][1]["start_date"] == "2024-01-01"
    assert seen[1][0] == weather.FORECAST_URL and seen[1][1]["forecast_days"] == 3


def test_weather_lookup_without_clickhouse(monkeypatch):
    monkeypatch.setattr(weather.config, "CLICKHOUSE_HOST", "")

    def get(url, params=None, timeout=None):
        i = WEATHER["daily"]["time"].index(params["start_date"])
        return Resp({"daily": {k: [v[i]] for k, v in WEATHER["daily"].items()}})

    monkeypatch.setattr(httpx, "get", get)
    assert weather.weather(date(2024, 1, 3)) == {"rain_mm": 0.0, "temp_max": 10.0}
    with pytest.raises(ValueError):
        weather.weather(date(2024, 1, 2))  # null rain row dropped -> nothing for that day


def event_row(title, address, start="2026-12-12T18:00:00+00:00", end="2026-12-12T20:00:00+00:00"):
    return {"title": title, "address_name": address, "date_start": start, "date_end": end}


def test_match_venue():
    assert events._match_venue("Stade de France, Saint-Denis", "Match") == "Stade de France"
    assert events._match_venue("", "Concert au PARC DES PRINCES") == "Parc des Princes"
    assert events._match_venue("Roland Garros", "Finale") == "Roland-Garros"
    assert events._match_venue("Rue de Rivoli", "Expo") is None


def test_fetch_upcoming_parses_filters_and_converts_to_paris(monkeypatch):
    captured = {}

    def get(url, params=None, timeout=None):
        captured.update(url=url, params=params)
        return Resp({"results": [
            event_row("PSG - OM", "Parc des Princes"),
            event_row("Concert", None),                 # no venue match -> dropped
            event_row("Expo", "Rue de Rivoli"),         # dropped
            event_row("Show", "Accor Arena - Bercy"),
        ]})

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(events.config, "CLICKHOUSE_HOST", "")
    out = events.fetch_upcoming(date(2026, 12, 12), date(2026, 12, 13))
    assert [e["venue"] for e in out] == ["Parc des Princes", "Accor Arena"]
    first = out[0]
    assert first["start_ts"] == "2026-12-12T19:00+01:00" and first["end_ts"] == "2026-12-12T21:00+01:00"
    assert first["size"] == 0 and first["station_ids"] == []
    where = captured["params"]["where"]
    assert "2026-12-12T00:00:00+01:00" in where and "2026-12-14T00:00:00+01:00" in where  # end day inclusive
    assert events.upcoming_events(date(2026, 12, 12))[0]["title"] == "PSG - OM"


def test_venue_station_ids_empty_in_stub_mode(monkeypatch):
    monkeypatch.setattr(events.config, "CLICKHOUSE_HOST", "host")
    monkeypatch.setattr(events.config, "USE_STUBS", True)
    assert events._venue_station_ids("Stade de France") == []
