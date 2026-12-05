"""Signals that change the crowd, and how each one reaches the forecast.

| Signal   | Known ahead?        | How it enters                                                         |
|----------|---------------------|-----------------------------------------------------------------------|
| Event    | yes (calendar)      | Timestral known covariate `event_flag` per station                    |
| Weather  | 1–7 days (forecast) | Timestral known covariates `rain_mm`, `temp_max` (Open-Meteo)         |
| Accident | no (live)           | Rule on top of Timestral: the closed station's forecast volume moves  |
|          |                     | to nearby stations, pro rata of their normal day (no new number)      |

Past event days come from the data itself: a day is an event day when one of the venue's stations has more
than 1.5× its usual same-weekday entries. Upcoming events come from the calendar (here: the operator).
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd
from langfuse import get_client, observe

from forecast_derek.config import DATA_DIR
from forecast_derek.stations import STATION_NAMES, VENUE_STATIONS

PARIS = (48.8566, 2.3522)
EVENT_THRESHOLD = 1.5


@dataclass
class Signal:
    kind: str  # "event" | "weather" | "accident"
    title: str
    source: str
    day: date
    venue: str
    known_ahead: str
    enters_as: str
    params: dict = field(default_factory=dict)

    @property
    def station_ids(self) -> list[str]:
        if self.kind == "accident":
            return [self.params["closed_station"], *nearby_stations(self.params["closed_station"])]
        return list(VENUE_STATIONS[self.venue])

    def as_dict(self) -> dict:
        return {"kind": self.kind, "title": self.title, "source": self.source, "day": str(self.day),
                "venue": self.venue, "known_ahead": self.known_ahead, "enters_as": self.enters_as,
                "params": self.params, "stations": [STATION_NAMES[s] for s in self.station_ids]}


def event_signal(venue: str, day: date, days: int = 1) -> Signal:
    return Signal(
        kind="event", title=f"Big event at {venue}", source="Event calendar", day=day, venue=venue,
        known_ahead="Weeks ahead", enters_as="Timestral covariate: event_flag = 1 on the event day(s)",
        params={"days": days},
    )


def weather_signal(venue: str, day: date, rain_mm: float, temp_max: float) -> Signal:
    return Signal(
        kind="weather", title=f"Weather change: {rain_mm:g} mm rain, {temp_max:g} °C max", source="Weather forecast",
        day=day, venue=venue, known_ahead="1–7 days ahead",
        enters_as="Timestral covariates: rain_mm and temp_max on the day",
        params={"rain_mm": rain_mm, "temp_max": temp_max},
    )


def accident_signal(closed_station: str, day: date, share: float) -> Signal:
    venue = next(v for v, stations in VENUE_STATIONS.items() if closed_station in stations)
    return Signal(
        kind="accident", title=f"Accident: {STATION_NAMES[closed_station]} closed", source="Incident feed / operator",
        day=day, venue=venue, known_ahead="Not known ahead (live)",
        enters_as="Rule on top of Timestral: the closed station's volume moves to nearby stations",
        params={"closed_station": closed_station, "share": share},
    )


def nearby_stations(station_id: str) -> list[str]:
    """Other stations of the same venue area(s) we forecast; one hop through shared stations."""
    areas = [set(s) for s in VENUE_STATIONS.values() if station_id in s]
    linked = set().union(*areas)
    for stations in VENUE_STATIONS.values():
        if linked & set(stations):
            linked |= set(stations)
    return sorted(linked - {station_id})


def detected_event_days(history: pd.DataFrame, station_ids: list[str]) -> pd.Series:
    """True on days when a station had > EVENT_THRESHOLD × its usual entries (median of the 8 previous same weekdays)."""
    ratios = []
    for station_id in station_ids:
        series = history[station_id]
        usual = pd.Series(np.nan, index=series.index)
        for weekday in range(7):
            same = series[series.index.day_of_week == weekday]
            usual.loc[same.index] = same.shift(1).rolling(8, min_periods=4).median()
        ratios.append(series / usual)
    return pd.concat(ratios, axis=1).max(axis=1).fillna(0) > EVENT_THRESHOLD


@observe(name="open_meteo.daily", as_type="tool", capture_input=False, capture_output=False)
def weather_daily(start: date, end: date) -> pd.DataFrame:
    """Daily rain (mm) and max temperature (°C) in Paris from the Open-Meteo archive, cached on disk."""
    cache = DATA_DIR / "weather" / "paris_daily.csv"
    if cache.exists():
        frame = pd.read_csv(cache, index_col=0, parse_dates=True)
        if frame.index.min() <= pd.Timestamp(start) and frame.index.max() >= pd.Timestamp(end):
            get_client().update_current_span(output={"source": "cache", "days": len(frame)})
            return frame.loc[str(start): str(end)]
    url = ("https://archive-api.open-meteo.com/v1/archive?"
           f"latitude={PARIS[0]}&longitude={PARIS[1]}&start_date={start}&end_date={end}"
           "&daily=precipitation_sum,temperature_2m_max&timezone=Europe%2FParis")
    with urllib.request.urlopen(url, timeout=30) as response:
        daily = json.load(response)["daily"]
    frame = pd.DataFrame({"rain_mm": daily["precipitation_sum"], "temp_max": daily["temperature_2m_max"]},
                         index=pd.to_datetime(daily["time"]))
    frame = frame.ffill().bfill()
    cache.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(cache)
    get_client().update_current_span(input={"start": str(start), "end": str(end)},
                                     output={"source": "open-meteo archive", "days": len(frame)})
    return frame
