"""Live and injected disruptions. Stub replaced by LOT 07."""
from datetime import datetime


def active_disruptions(at: datetime) -> list[dict]:
    """Returns disruptions active at the given time (line, from/to station, source).

    Stub: one injected incident on line 9. Replaced by LOT 07.
    """
    return [{"line": "9", "from_station": "Exelmans", "to_station": "Porte de Saint-Cloud",
             "source": "injected"}]
