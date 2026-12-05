"""Ten scenarios (match, rain, holiday, disruption) run through the agents with controlled inputs.

Inputs are forced by replacing the source functions for the duration of one run, so the same scenario gives the
same context in stub mode and in live mode. Nothing is written to the disruptions table.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sources import calendar as calendar_source
from sources import disruptions as disruptions_source
from sources import events as events_source
from sources import weather as weather_source

MATCH = {"venue": "Parc des Princes", "title": "PSG match", "size": 47000, "station_ids": ["71200", "71201", "71202"]}
DISRUPTION_L9 = {"line": "9", "from_station": "Exelmans", "to_station": "Porte de Saint-Cloud", "source": "injected"}


@dataclass
class Scenario:
    name: str
    side: str  # "traveler" or "operator"
    day: date
    match: bool = False
    rain_mm: float = 0.0
    holiday: bool = False
    disruption: bool = False

    @property
    def description(self) -> str:
        parts = ["match at Parc des Princes" if self.match else "no event",
                 f"rain {self.rain_mm} mm" if self.rain_mm else "dry", "bank holiday" if self.holiday else "normal day",
                 "line 9 disrupted" if self.disruption else "no disruption"]
        return f"{self.day:%A %d %B %Y}, evening: " + ", ".join(parts)

    @property
    def at(self) -> datetime:
        return datetime.combine(self.day, datetime.min.time()).replace(hour=22, minute=45)


def _next(weekday: int, after: date = date(2026, 12, 7)) -> date:
    return after + timedelta(days=(weekday - after.weekday()) % 7)


TUESDAY, SATURDAY = _next(1), _next(5)
HOLIDAY = date(2026, 12, 25)

SCENARIOS = [
    Scenario("match_rain", "operator", SATURDAY, match=True, rain_mm=6.0),
    Scenario("match_dry", "operator", SATURDAY, match=True),
    Scenario("no_match_rain", "traveler", TUESDAY, rain_mm=6.0),
    Scenario("no_match_dry", "traveler", TUESDAY),
    Scenario("match_holiday", "operator", HOLIDAY, match=True, holiday=True),
    Scenario("holiday_quiet", "traveler", HOLIDAY, holiday=True),
    Scenario("match_disruption", "traveler", SATURDAY, match=True, disruption=True),
    Scenario("disruption_only", "traveler", TUESDAY, disruption=True),
    Scenario("disruption_rain_operator", "operator", TUESDAY, rain_mm=6.0, disruption=True),
    Scenario("match_rain_disruption", "operator", SATURDAY, match=True, rain_mm=6.0, disruption=True),
]


@contextmanager
def forced_inputs(scenario: Scenario):
    """Replace the source functions with the scenario's facts; restore them afterwards."""
    originals = (events_source.upcoming_events, weather_source.weather, calendar_source.calendar,
                 disruptions_source.active_disruptions)
    events_source.upcoming_events = lambda day: (
        [{**MATCH, "end_ts": f"{day.isoformat()}T22:45"}] if scenario.match else [])
    weather_source.weather = lambda day: {"rain_mm": scenario.rain_mm, "temp_max": 8.5}
    calendar_source.calendar = lambda day: {"bank_holiday": scenario.holiday, "school_holiday": scenario.holiday,
                                            "day_of_week": day.weekday()}
    disruptions_source.active_disruptions = lambda at: [DISRUPTION_L9] if scenario.disruption else []
    try:
        yield
    finally:
        (events_source.upcoming_events, weather_source.weather, calendar_source.calendar,
         disruptions_source.active_disruptions) = originals
