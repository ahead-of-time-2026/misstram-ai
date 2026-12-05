"""Upcoming events per venue. Stub replaced by LOT 02."""
from datetime import date


def upcoming_events(day: date) -> list[dict]:
    """Returns events of the day: venue, end_ts, size, station_ids.

    Stub: PSG match at Parc des Princes. Replaced by LOT 02.
    """
    return [{"venue": "Parc des Princes", "title": "PSG match", "end_ts": f"{day.isoformat()}T22:45",
             "size": 47000, "station_ids": ["71200", "71201", "71202"]}]
