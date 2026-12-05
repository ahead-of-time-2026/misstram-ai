"""Tools the agents call: sources, Timestral forecast, crowd numbers, redistribution.

Every tool runs inside `recorder.step(...)`, so it shows as a span in Langfuse, as a step in the run summary
(with its exact SQL and forecast call), and its output lands in `agent_outputs`.
"""
import hashlib
import logging
from datetime import date, datetime

import pandas as pd

from common import config
from common.models import ContextCovariates, Disruption
from forecast import disruption as disruption_module
from forecast import service as forecast_service
from sources import calendar as calendar_source
from sources import disruptions as disruptions_source
from sources import events as events_source
from sources import itineraries as itineraries_source
from sources import weather as weather_source

from agents.handoffs import ForecastRequest, StationForecast
from agents.recorder import RunRecorder

log = logging.getLogger(__name__)

FORECAST_TOOL = {
    "type": "function",
    "function": {
        "name": "forecast_station_days",
        "description": "Forecast daily entries at metro/RER stations with Timestral (quantiles). "
                       "Call it once with every station that matters for the decision.",
        "parameters": {
            "type": "object",
            "properties": {
                "station_ids": {"type": "array", "items": {"type": "string"},
                                "description": "Station ids to forecast (itinerary legs, event venues, disrupted line)"},
                "start": {"type": "string", "description": "First forecast day, YYYY-MM-DD"},
                "horizon_days": {"type": "integer", "minimum": 1, "maximum": 7},
                "with_events": {"type": "boolean", "description": "Use event covariates (event_flag, event_size)"},
                "model": {"type": "string", "enum": ["mistralai/Timestral-28M", "mistralai/Timestral-209M"],
                          "description": "28M for many stations, 209M for a few demo-critical stations"},
                "reason": {"type": "string", "description": "One sentence: why these stations and this model"},
            },
            "required": ["station_ids", "start", "horizon_days", "with_events", "model"],
        },
    },
}


def gather_context(recorder: RunRecorder, day: date) -> dict:
    """Raw context for the context agent: events, weather, calendar."""
    with recorder.step("context", "sources.context", {"day": day}) as record:
        raw = {"events": events_source.upcoming_events(day), "weather": weather_source.weather(day),
               "calendar": calendar_source.calendar(day)}
        record.args["events_found"] = len(raw["events"])
    recorder.output("tool.context", raw)
    return raw


def build_covariates(day: date, raw: dict) -> ContextCovariates:
    """Covariates come straight from the sources; the agent never makes them up."""
    return ContextCovariates(
        day=day, rain_mm=float(raw["weather"].get("rain_mm", 0.0)), temp_max=float(raw["weather"].get("temp_max", 0.0)),
        bank_holiday=bool(raw["calendar"].get("bank_holiday", False)),
        school_holiday=bool(raw["calendar"].get("school_holiday", False)),
        day_of_week=int(raw["calendar"].get("day_of_week", day.weekday())), events=raw["events"],
    )


def list_disruptions(recorder: RunRecorder, at: datetime) -> list[Disruption]:
    with recorder.step("disruption", "sources.active_disruptions", {"at": at}):
        active = [Disruption.model_validate(item) for item in disruptions_source.active_disruptions(at)]
    recorder.output("tool.disruptions", [item.model_dump(mode="json") for item in active])
    return active


def candidate_itineraries(recorder: RunRecorder, origin, destination, depart_at: datetime) -> list[dict]:
    with recorder.step("itinerary", "sources.candidate_itineraries",
                       {"from": origin, "to": destination, "depart_at": depart_at}):
        candidates = itineraries_source.candidate_itineraries(origin, destination, depart_at)
    recorder.output("tool.itineraries", candidates)
    return candidates


def run_forecast(recorder: RunRecorder, request: ForecastRequest) -> str:
    """Timestral call chosen by the orchestrator. Returns the forecast run id."""
    args = request.model_dump(mode="json")
    with recorder.step("forecast", "forecast_station_days", args) as record:
        record.timestral_call = (
            f"forecast_station_days(station_ids={request.station_ids}, start={request.start.isoformat()}, "
            f"horizon_days={request.horizon_days}, with_events={request.with_events}, model='{request.model}')")
        forecast_run_id = forecast_service.forecast_station_days(
            request.station_ids, request.start, request.horizon_days,
            with_events=request.with_events, model=request.model)
        record.args["forecast_run_id"] = forecast_run_id
    recorder.output("tool.forecast_station_days", {**args, "forecast_run_id": forecast_run_id})
    return forecast_run_id


CROWD_SQL = """
SELECT f.station_id AS station_id,
       any(s.name) AS name,
       argMax(f.q10, f.source = 'disruption') AS q10,
       argMax(f.q50, f.source = 'disruption') AS q50,
       argMax(f.q90, f.source = 'disruption') AS q90,
       any(n.normal) AS normal,
       any(p.share) AS share
FROM forecasts AS f
LEFT JOIN stations AS s ON s.station_id = f.station_id
LEFT JOIN (
    SELECT station_id, median(entries) AS normal
    FROM ridership_daily
    WHERE day >= {day:Date} - 56 AND day < {day:Date} AND toDayOfWeek(day) = toDayOfWeek({day:Date})
    GROUP BY station_id
) AS n ON n.station_id = f.station_id
LEFT JOIN (
    SELECT station_id, argMax(share, quarter) AS share
    FROM hourly_profile
    WHERE day_type = {day_type:String} AND hour = {hour:UInt8}
    GROUP BY station_id
) AS p ON p.station_id = f.station_id
WHERE f.run_id = {run_id:String} AND f.target_day = {day:Date} AND f.target_hour IS NULL
GROUP BY f.station_id
""".strip()


def _day_type(day: date, school_holiday: bool) -> str:
    """IDFM day types used by the hourly profiles."""
    if day.weekday() == 6:
        return "DIJFP"
    if day.weekday() == 5:
        return "SAVS" if school_holiday else "SAHV"
    return "JOVS" if school_holiday else "JOHV"


def crowd_numbers(recorder: RunRecorder, forecast_run_id: str, station_ids: list[str], at: datetime,
                  school_holiday: bool = False) -> dict[str, StationForecast]:
    """Read the Timestral quantiles of a forecast run and turn them into ratios to normal and hourly entries."""
    parameters = {"run_id": forecast_run_id, "day": at.date(), "hour": at.hour,
                  "day_type": _day_type(at.date(), school_holiday)}
    result: dict[str, StationForecast] = {}
    with recorder.step("forecast", "crowd_numbers", parameters) as record:
        try:
            df = recorder.run_sql(record, CROWD_SQL, parameters)
        except Exception as error:  # tables not there yet (LOT 01 / LOT 05)
            log.warning("Crowd query failed: %s", str(error)[:200])
            df = None
        if df is not None:
            for row in df.itertuples():
                if pd.isna(row.normal) or not row.normal or pd.isna(row.share):
                    continue
                result[row.station_id] = StationForecast(
                    station_id=row.station_id, name=row.name or row.station_id,
                    ratio_q10=row.q10 / row.normal, ratio_q50=row.q50 / row.normal, ratio_q90=row.q90 / row.normal,
                    entries_hour_q10=row.q10 * row.share, entries_hour_q50=row.q50 * row.share,
                    entries_hour_q90=row.q90 * row.share)
        if not result and config.USE_STUBS:
            result = {station_id: _stub_forecast(station_id) for station_id in station_ids}
        record.args["stations_with_numbers"] = len(result)
    recorder.output("tool.crowd_numbers", {k: v.model_dump() for k, v in result.items()})
    return result


def _stub_forecast(station_id: str) -> StationForecast:
    """USE_STUBS only: fixed per-station placeholder until LOT 05 writes real Timestral rows."""
    seed = int(hashlib.sha256(station_id.encode()).hexdigest(), 16)
    q50 = 0.9 + (seed % 100) / 100
    normal_hour = 1500 + seed % 2500
    return StationForecast(station_id=station_id, name=station_id, ratio_q10=round(q50 * 0.8, 2),
                           ratio_q50=round(q50, 2), ratio_q90=round(q50 * 1.25, 2),
                           entries_hour_q10=round(normal_hour * q50 * 0.8), entries_hour_q50=round(normal_hour * q50),
                           entries_hour_q90=round(normal_hour * q50 * 1.25), source="stub")


def redistribute(recorder: RunRecorder, disruption: Disruption, at: datetime, forecast_run_id: str) -> list[dict]:
    """Move the closed line's Timestral load onto nearby lines (rule-based scenario, LOT 06)."""
    payload = disruption.model_dump(mode="json")
    with recorder.step("disruption", "forecast.disruption", {"disruption": payload, "at": at}) as record:
        if hasattr(disruption_module, "apply_disruption"):
            record.tool = "forecast.disruption.apply_disruption"
            adjustments = disruption_module.apply_disruption(forecast_run_id, payload)
        else:
            record.tool = "forecast.disruption.redistribute"
            adjustments = disruption_module.redistribute(payload, at)
    recorder.output("tool.redistribution", adjustments)
    return adjustments
