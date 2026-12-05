"""Forecast service. Stub replaced by LOT 05."""
import uuid
from datetime import date


def forecast_station_days(station_ids: list[str], start: date, horizon_days: int,
                          with_events: bool = True, model: str = "mistralai/Timestral-28M") -> str:
    """Runs Timestral, writes rows to ClickHouse `forecasts`, returns the run_id.

    Stub: returns a fresh run id without forecasting. Replaced by LOT 05.
    """
    return str(uuid.uuid4())
