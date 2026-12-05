"""Tools the agents call: sources, Timestral forecast, crowd numbers, redistribution.

Every tool runs inside `recorder.step(...)`, so it shows as a span in Langfuse, as a step in the run summary
(with its exact SQL and forecast call), and its output lands in `agent_outputs`.
"""
import hashlib
import logging
from datetime import date, datetime

import httpx
import pandas as pd

from common import clickhouse, config
from common.models import ContextCovariates, Disruption
from forecast import disruption as disruption_module
from forecast import hourly as hourly_module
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


STORED_EVENTS_SQL = """
SELECT e.venue AS venue, e.title AS title, e.start_ts AS start_ts, e.end_ts AS end_ts, e.size AS size,
       e.source AS source, groupArray(vs.station_id) AS station_ids
FROM events_upcoming AS e
LEFT JOIN venue_stations AS vs ON vs.venue = e.venue
WHERE toDate(e.start_ts) = {day:Date}
GROUP BY venue, title, start_ts, end_ts, size, source
""".strip()


def _paris(value) -> str:
    """`events_upcoming` stores UTC (see sources/events.load_upcoming); show Paris time like the live source."""
    stamp = pd.Timestamp(value)
    stamp = stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp
    return stamp.tz_convert("Europe/Paris").isoformat(timespec="minutes")


def _stored_events(recorder: RunRecorder, record, day: date) -> list[dict]:
    """Events of the day already stored in `events_upcoming` (same rows the Timestral covariates use)."""
    try:
        df = recorder.run_sql(record, STORED_EVENTS_SQL, {"day": day})
    except Exception as error:
        log.warning("events_upcoming not readable: %s", str(error)[:200])
        return []
    return [{"venue": r.venue, "title": r.title, "start_ts": _paris(r.start_ts), "end_ts": _paris(r.end_ts),
             "size": int(r.size), "source": r.source,
             "station_ids": [int(i) for i in r.station_ids if i]} for r in df.itertuples()]


def _weather(recorder: RunRecorder, record, day: date) -> dict:
    """Weather of the day from `weather_daily` (the Timestral covariate), else the live source."""
    try:
        df = recorder.run_sql(record, "SELECT rain_mm, temp_max FROM weather_daily FINAL WHERE day = {day:Date}",
                              {"day": day})
        if not df.empty:
            return {"rain_mm": float(df.rain_mm.iloc[0]), "temp_max": float(df.temp_max.iloc[0])}
    except Exception as error:
        log.warning("weather_daily not readable: %s", str(error)[:200])
    try:
        return weather_source.weather(day)
    except Exception as error:  # rate-limited or down: no weather driver rather than a failed run
        log.warning("Weather unavailable: %s", str(error)[:200])
        return {}


def gather_context(recorder: RunRecorder, day: date) -> dict:
    """Raw context for the context agent: events (live source + stored rows), weather, calendar."""
    with recorder.step("context", "sources.context", {"day": day}) as record:
        try:
            live = events_source.upcoming_events(day)
        except Exception as error:  # the open data portal is down: stored rows still count
            log.warning("Live events unavailable: %s", str(error)[:200])
            live = []
        events = {(e["venue"], e["title"]): e for e in _stored_events(recorder, record, day) + live}
        for event in events.values():
            event["station_ids"] = [str(sid) for sid in event.get("station_ids", [])]
        raw = {"events": list(events.values()), "weather": _weather(recorder, record, day),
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


def itineraries_avoiding(recorder: RunRecorder, origin, destination, depart_at: datetime,
                         closed_station_ids: list[str]) -> list[dict]:
    """Ask the journey planner again, forbidding the closed stations of a disrupted segment."""
    (olat, olon), (dlat, dlon) = itineraries_source._coords(origin), itineraries_source._coords(destination)
    params = {"from": f"{olon};{olat}", "to": f"{dlon};{dlat}", "datetime": depart_at.strftime("%Y%m%dT%H%M%S"),
              "count": 3, "forbidden_uris[]": [f"stop_area:IDFM:{sid}" for sid in closed_station_ids]}
    candidates: list[dict] = []
    with recorder.step("itinerary", "navitia.journeys_avoiding_closed_stations", params) as record:
        try:
            response = httpx.get(itineraries_source.NAVITIA_URL, params=params,
                                 headers={"apikey": config.PRIM_API_KEY}, timeout=15)
            response.raise_for_status()
            candidates = itineraries_source.parse_journeys(response.json())[:3]
        except Exception as error:
            log.warning("Alternative journeys unavailable: %s", str(error)[:200])
        record.args["found"] = len(candidates)
    recorder.output("tool.itineraries_avoiding", candidates)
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
    with recorder.step("forecast", "forecast.hourly.materialize_hourly", {"forecast_run_id": forecast_run_id}) as record:
        record.sql = "INSERT INTO forecasts ... SELECT ... FROM hourly_forecast WHERE run_id = {run_id:String}"
        record.args["hourly_rows"] = hourly_module.materialize_hourly(forecast_run_id)
    recorder.output("tool.forecast_station_days", {**args, "forecast_run_id": forecast_run_id})
    return forecast_run_id


AREA_SQL = """
SELECT toString(n.station_id) AS station_id
FROM stations AS n
CROSS JOIN (
    SELECT lat, lon FROM stations
    WHERE has(lines, {line_label:String})
      AND lat BETWEEN {lat_lo:Float64} - 0.002 AND {lat_hi:Float64} + 0.002
      AND lon BETWEEN {lon_lo:Float64} - 0.002 AND {lon_hi:Float64} + 0.002
) AS c
WHERE geoDistance(n.lon, n.lat, c.lon, c.lat) <= {radius_m:Float64}
GROUP BY n.station_id
""".strip()


CLOSED_SQL = """
SELECT toString(station_id) AS station_id FROM stations
WHERE has(lines, {line_label:String})
  AND lat BETWEEN {lat_lo:Float64} - 0.002 AND {lat_hi:Float64} + 0.002
  AND lon BETWEEN {lon_lo:Float64} - 0.002 AND {lon_hi:Float64} + 0.002
""".strip()


def disruption_area(recorder: RunRecorder, disruptions: list[Disruption]) -> tuple[list[str], list[str]]:
    """Stations of a disrupted segment and every station within the redistribution radius.

    The redistribution can only move load onto stations Timestral forecast in the same run, so these stations are
    offered to the orchestrator's forecast choice. Returns (area station ids, closed station ids).
    """
    found: list[str] = []
    closed: list[str] = []
    payload = [d.model_dump(mode="json") for d in disruptions]
    with recorder.step("disruption", "disruption_area", {"disruptions": payload}) as record:
        for item in disruptions:
            try:
                client = clickhouse.get_client()
                ends = [disruption_module._station_id(client, item.from_station),
                        disruption_module._station_id(client, item.to_station)]
                label = disruption_module._line_label(client, item.line)
                coords = recorder.run_sql(record, "SELECT lat, lon FROM stations WHERE station_id IN "
                                          "{ids:Array(UInt32)}", {"ids": [e for e in ends if e]})
                if coords.empty:
                    continue
                box = {"line_label": label, "lat_lo": coords.lat.min(), "lat_hi": coords.lat.max(),
                       "lon_lo": coords.lon.min(), "lon_hi": coords.lon.max()}
                df = recorder.run_sql(record, AREA_SQL, {**box, "radius_m": disruption_module.RADIUS_M})
                found += df["station_id"].tolist() if "station_id" in df else []
                segment = recorder.run_sql(record, CLOSED_SQL, box)
                closed += segment["station_id"].tolist() if "station_id" in segment else []
            except Exception as error:
                log.warning("Disruption area failed: %s", str(error)[:200])
        record.args["stations"] = len(set(found))
        record.args["closed"] = sorted(set(closed))
    return list(dict.fromkeys(found)), list(dict.fromkeys(closed))


CROWD_SQL = """
SELECT toString(h.station_id) AS station_id,
       any(s.name) AS name,
       any(s.lines) AS lines,
       any(h.normal_q50) AS normal,
       any(if(d.has_scenario = 1, d.q10, h.q10)) AS q10,
       any(if(d.has_scenario = 1, d.q50, h.q50)) AS q50,
       any(if(d.has_scenario = 1, d.q90, h.q90)) AS q90,
       any(d.has_scenario) AS has_scenario
FROM hourly_forecast AS h
LEFT JOIN stations AS s ON s.station_id = h.station_id
LEFT JOIN (
    SELECT station_id, argMax(q10, created_at) AS q10, argMax(q50, created_at) AS q50,
           argMax(q90, created_at) AS q90, 1 AS has_scenario
    FROM forecasts
    WHERE run_id = {run_id:String} AND source = 'disruption' AND target_day = {day:Date}
      AND target_hour = {hour:UInt8}
    GROUP BY station_id
) AS d ON d.station_id = h.station_id
WHERE h.run_id = {run_id:String} AND h.target_day = {day:Date} AND h.hour = {hour:UInt8}
GROUP BY h.station_id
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
    parameters = {"run_id": forecast_run_id, "day": at.date(), "hour": at.hour}
    result: dict[str, StationForecast] = {}
    with recorder.step("forecast", "crowd_numbers", parameters) as record:
        try:
            df = recorder.run_sql(record, CROWD_SQL, parameters)
        except Exception as error:  # tables not there yet (LOT 01 / LOT 05)
            log.warning("Crowd query failed: %s", str(error)[:200])
            df = None
        if df is not None:
            for row in df.itertuples():
                if pd.isna(row.normal) or not row.normal:
                    continue
                result[row.station_id] = StationForecast(
                    station_id=row.station_id, name=row.name or row.station_id, lines=list(row.lines),
                    ratio_q10=row.q10 / row.normal, ratio_q50=row.q50 / row.normal, ratio_q90=row.q90 / row.normal,
                    entries_hour_q10=row.q10, entries_hour_q50=row.q50, entries_hour_q90=row.q90,
                    normal_hour=row.normal, source="disruption" if row.has_scenario == 1 else "timestral")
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
        record.tool = "forecast.disruption.apply_disruption"
        record.sql = "SELECT * FROM redistribution_adjusted(...); SELECT * FROM redistribution_flows(...)"
        adjusted = disruption_module.apply_disruption(forecast_run_id, payload)
        redirected = adjusted.attrs.get("redirected")
        adjustments = []
        if redirected is not None and not redirected.empty:
            hour_rows = redirected[(pd.to_datetime(redirected.target_day).dt.date == at.date())
                                   & (redirected.target_hour == at.hour)]
            adjustments = [{"station_id": str(r.station_id), "redirected_travelers": int(round(r.redirected_q90)),
                            "redirected_q50": int(round(r.redirected_q50)), "hour": int(r.target_hour),
                            "from_stations": [str(x) for x in r.from_stations]} for r in hour_rows.itertuples()]
        record.args["adjusted_rows"] = len(adjusted)
        record.args["receiving_stations"] = len(adjustments)
    recorder.output("tool.redistribution", adjustments)
    return adjustments
