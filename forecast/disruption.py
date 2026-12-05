"""Disruption redistribution. Stub replaced by LOT 06."""
from datetime import datetime


def redistribute(disruption: dict, at: datetime) -> list[dict]:
    """Moves the closed line's expected load onto nearby lines, returns per-station adjustments.

    Stub: returns one fixed adjustment around line 9. Replaced by LOT 06.
    """
    return [{"station_id": "71135", "name": "Bercy", "extra_ratio_q90": 0.18,
             "from_line": disruption.get("line", "9")}]
