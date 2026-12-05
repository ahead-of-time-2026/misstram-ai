"""Known covariates for Timestral: values known in advance over the history AND the horizon.

- day of week (categorical)
- bank holiday (0/1), computed locally for metropolitan France
- school holiday, zone C / Paris (0/1), from ClickHouse `calendar_daily` when loaded
- event at a venue served by the station (0/1), from ClickHouse `events_history` / `events_upcoming`

Disruptions are not covariates (no history): see docs/architecture.md.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import db


def easter_sunday(year: int) -> date:
    """Gregorian Easter (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def bank_holidays(year: int) -> set[date]:
    """The 11 bank holidays of metropolitan France."""
    easter = easter_sunday(year)
    return {
        date(year, 1, 1),
        easter + timedelta(days=1),  # Easter Monday
        date(year, 5, 1),
        date(year, 5, 8),
        easter + timedelta(days=39),  # Ascension
        easter + timedelta(days=50),  # Whit Monday
        date(year, 7, 14),
        date(year, 8, 15),
        date(year, 11, 1),
        date(year, 11, 11),
        date(year, 12, 25),
    }


def calendar_covariates(days: pd.DatetimeIndex) -> pd.DataFrame:
    """day_of_week (0 = Monday), bank_holiday and school_holiday (NaN when unknown) for each day."""
    holidays = set().union(*(bank_holidays(y) for y in range(days.min().year, days.max().year + 1)))
    frame = pd.DataFrame(index=days)
    frame["day_of_week"] = days.dayofweek.astype(float)
    frame["bank_holiday"] = [1.0 if d.date() in holidays else 0.0 for d in days]
    frame["school_holiday"] = np.nan
    if db.has_table("calendar_daily"):
        school = db.client().query_df(
            "SELECT toDate(day) AS day, toFloat64(school_holiday) AS school_holiday FROM calendar_daily"
        )
        school = school.set_index(pd.to_datetime(school["day"]))["school_holiday"]
        frame["school_holiday"] = school.reindex(days).to_numpy()
    return frame


def event_flags(station_ids: list[str], days: pd.DatetimeIndex) -> pd.DataFrame | None:
    """1.0 on days with an event at a venue served by the station, else 0.0.

    Returns None when no event table is loaded yet, so callers can say "no event covariate".
    """
    tables = [t for t in ("events_history", "events_upcoming") if db.has_table(t)]
    if not tables:
        return None
    union = " UNION ALL ".join(
        f"SELECT toDate(start_ts) AS day, toString(arrayJoin(station_ids)) AS station_id FROM {t}" for t in tables
    )
    events = db.client().query_df(f"SELECT DISTINCT day, station_id FROM ({union})")
    flags = pd.DataFrame(0.0, index=days, columns=list(station_ids))
    for row in events.itertuples():
        day = pd.Timestamp(row.day)
        if row.station_id in flags.columns and day in flags.index:
            flags.loc[day, row.station_id] = 1.0
    return flags
