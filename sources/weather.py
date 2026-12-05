"""Daily weather for Paris from Open-Meteo (archive + 7-day forecast)."""
from datetime import date, timedelta

import httpx
import pandas as pd

from common import config

PARIS = {"latitude": 48.8566, "longitude": 2.3522, "timezone": "Europe/Paris"}
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
DAILY = "precipitation_sum,temperature_2m_max,temperature_2m_min"
HISTORY_START = date(2022, 1, 1)
HISTORY_END = date(2026, 6, 30)
# The archive lags a few days behind today; days after it come from the forecast API.
ARCHIVE_LAG_DAYS = 5


def _to_frame(payload: dict, is_forecast: bool) -> pd.DataFrame:
    daily = payload["daily"]
    df = pd.DataFrame({
        "day": pd.to_datetime(daily["time"]).date,
        "rain_mm": daily["precipitation_sum"],
        "temp_max": daily["temperature_2m_max"],
        "temp_min": daily["temperature_2m_min"],
    })
    df["is_forecast"] = int(is_forecast)
    return df.dropna(subset=["rain_mm", "temp_max"])


def fetch_archive(start: date, end: date) -> pd.DataFrame:
    """Observed daily weather between two dates (inclusive)."""
    params = {**PARIS, "start_date": start.isoformat(), "end_date": end.isoformat(), "daily": DAILY}
    response = httpx.get(ARCHIVE_URL, params=params, timeout=60)
    response.raise_for_status()
    return _to_frame(response.json(), is_forecast=False)


def fetch_forecast(days: int = 7) -> pd.DataFrame:
    """Forecast for the next days, today included."""
    params = {**PARIS, "daily": DAILY, "forecast_days": days}
    response = httpx.get(FORECAST_URL, params=params, timeout=60)
    response.raise_for_status()
    return _to_frame(response.json(), is_forecast=True)


def load_weather(start: date = HISTORY_START, end: date = HISTORY_END) -> int:
    """Fill `weather_daily` with history from start to end, plus the next 7 days. Returns the row count."""
    from common.clickhouse import get_client, insert_df

    frames = [fetch_archive(start, end), fetch_forecast(7)]
    df = pd.concat(frames).drop_duplicates(subset="day", keep="last").sort_values("day")
    # Forecast rows replace nothing that history already holds: history wins when both exist.
    history = frames[0]
    df = df[~(df["day"].isin(history["day"]) & (df["is_forecast"] == 1))]
    get_client().command("TRUNCATE TABLE IF EXISTS weather_daily")
    insert_df("weather_daily", df[["day", "rain_mm", "temp_max", "temp_min", "is_forecast"]])
    return len(df)


def weather(day: date) -> dict:
    """Returns rain_mm and temp_max for the day (history or forecast).

    Reads `weather_daily` when ClickHouse is configured, otherwise asks Open-Meteo directly.
    """
    if config.CLICKHOUSE_HOST and not config.USE_STUBS:
        from common.clickhouse import query_df

        df = query_df("SELECT rain_mm, temp_max FROM weather_daily WHERE day = {day:Date}", {"day": day})
        if not df.empty:
            return {"rain_mm": float(df.iloc[0]["rain_mm"]), "temp_max": float(df.iloc[0]["temp_max"])}
    if day <= date.today() - timedelta(days=ARCHIVE_LAG_DAYS):
        df = fetch_archive(day, day)
    else:
        df = fetch_forecast(7)
        df = df[df["day"] == day]
    if df.empty:
        raise ValueError(f"No weather available for {day}")
    row = df.iloc[0]
    return {"rain_mm": float(row["rain_mm"]), "temp_max": float(row["temp_max"])}


if __name__ == "__main__":
    print(f"weather_daily rows loaded: {load_weather()}")
