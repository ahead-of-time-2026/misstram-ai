"""Bank and school holidays. Stub replaced by LOT 02."""
from datetime import date


def calendar(day: date) -> dict:
    """Returns bank_holiday, school_holiday and day_of_week for the day.

    Stub: derives the weekday only. Replaced by LOT 02.
    """
    return {"bank_holiday": False, "school_holiday": False, "day_of_week": day.weekday()}
