"""Bank holidays, school holidays (zone C, Paris), strike days and day of week."""
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

from common import config

BANK_HOLIDAY_URL = "https://calendrier.api.gouv.fr/jours-feries/metropole/{year}.json"
SCHOOL_URL = ("https://data.education.gouv.fr/api/explore/v2.1/catalog/datasets/"
              "fr-en-calendrier-scolaire/records")
PARIS_TZ = ZoneInfo("Europe/Paris")
FIRST_YEAR, LAST_YEAR = 2022, 2027


@lru_cache(maxsize=None)
def bank_holidays(year: int) -> frozenset[date]:
    """Public holidays of mainland France for one year."""
    response = httpx.get(BANK_HOLIDAY_URL.format(year=year), timeout=30)
    response.raise_for_status()
    return frozenset(date.fromisoformat(d) for d in response.json())


@lru_cache(maxsize=1)
def school_holiday_periods() -> tuple[tuple[date, date], ...]:
    """School holiday periods (first day off, first day back) for zone C, Paris.

    The dataset stores midnight Paris time in UTC, so dates are converted back to Paris.
    """
    params = {
        "where": 'zones="Zone C" and location="Paris" and start_date>="2021-12-01"',
        "select": "start_date,end_date",
        "order_by": "start_date",
        "limit": 100,
    }
    response = httpx.get(SCHOOL_URL, params=params, timeout=30)
    response.raise_for_status()
    periods = []
    for row in response.json()["results"]:
        start = datetime.fromisoformat(row["start_date"]).astimezone(PARIS_TZ).date()
        end = datetime.fromisoformat(row["end_date"]).astimezone(PARIS_TZ).date()
        periods.append((start, end))
    return tuple(periods)


def is_school_holiday(day: date) -> bool:
    """True when the day falls inside a zone C holiday (the end date is the first day back)."""
    return any(start <= day < end for start, end in school_holiday_periods())


def calendar(day: date) -> dict:
    """Returns bank_holiday, school_holiday and day_of_week (Monday = 0) for the day."""
    return {
        "bank_holiday": day in bank_holidays(day.year),
        "school_holiday": is_school_holiday(day),
        "day_of_week": day.weekday(),
    }


STRIKE_CSV = Path(__file__).resolve().parent.parent / "data" / "strike_days.csv"


def strike_dates() -> set[date]:
    """Strike days listed in data/strike_days.csv."""
    return set(pd.read_csv(STRIKE_CSV)["date"].map(date.fromisoformat))


def calendar_frame(first_year: int = FIRST_YEAR, last_year: int = LAST_YEAR) -> pd.DataFrame:
    """One row per day between 1 January of first_year and 31 December of last_year."""
    days = pd.date_range(date(first_year, 1, 1), date(last_year, 12, 31)).date
    strikes = strike_dates()
    return pd.DataFrame({
        "day": days,
        "bank_holiday": [int(d in bank_holidays(d.year)) for d in days],
        "school_holiday": [int(is_school_holiday(d)) for d in days],
        "day_of_week": [d.weekday() for d in days],
        "strike": [int(d in strikes) for d in days],
    })


def load_calendar() -> int:
    """Fill `calendar_daily`. Returns the row count."""
    from common.clickhouse import insert_df

    df = calendar_frame()
    insert_df("calendar_daily", df)
    return len(df)


if __name__ == "__main__":
    print(f"calendar_daily rows loaded: {load_calendar()}")
