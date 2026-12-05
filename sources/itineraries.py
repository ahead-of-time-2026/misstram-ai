"""Journey candidates. Stub replaced by LOT 07."""
from datetime import datetime


def candidate_itineraries(origin, destination, depart_at: datetime) -> list[dict]:
    """Returns 3 candidate itineraries with legs and station ids.

    Stub: fixed Paris example. Replaced by LOT 07.
    """
    return [
        {"summary": "Line 9 direct", "arrival_scheduled": "23:12",
         "legs": [{"mode": "metro", "line": "9", "from": "Exelmans", "to": "Bastille",
                   "from_station_id": "71000", "to_station_id": "71001"}]},
        {"summary": "Line 10 then line 1", "arrival_scheduled": "23:18",
         "legs": [{"mode": "metro", "line": "10", "from": "Porte d'Auteuil", "to": "Odeon",
                   "from_station_id": "71002", "to_station_id": "71003"},
                  {"mode": "metro", "line": "1", "from": "Odeon", "to": "Bastille",
                   "from_station_id": "71003", "to_station_id": "71001"}]},
        {"summary": "Line 6 then line 8", "arrival_scheduled": "23:25",
         "legs": [{"mode": "metro", "line": "6", "from": "Trocadero", "to": "Bercy",
                   "from_station_id": "71004", "to_station_id": "71135"}]},
    ]
