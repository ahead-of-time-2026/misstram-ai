"""Live and injected disruptions.

Real-time only: PRIM has no history of past disruptions, so nothing here is used to train
a forecast. Live messages come from the Navitia `line_reports` of the metro and RER modes
(PRIM marketplace); injected incidents (`POST /api/demo/incident`) are read back from the
`disruptions` table. Live rows are also stored there with source `prim`.
"""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from common import config
from common.tracing import span

BASE_URL = "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/physical_modes"
MODES = ["physical_mode:Metro", "physical_mode:RapidTransit"]
LINE_IN_TITLE = re.compile(r"(?:Métro|RER|Ligne)\s+([0-9]+\s?bis|[0-9]+|[A-E])\b", re.IGNORECASE)
PARIS = ZoneInfo("Europe/Paris")
INJECTED_WINDOW = (timedelta(hours=12), timedelta(hours=3))  # before / after `at` (tolerates UTC vs local)


def _parse(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%dT%H%M%S")


def _station_id(stop_area_id: str) -> str:
    return stop_area_id.rsplit(":", 1)[-1]


def _title(impact: dict) -> str:
    texts = {m["channel"]["types"][0]: m["text"] for m in impact.get("messages", []) if m["channel"].get("types")}
    return texts.get("title") or next(iter(texts.values()), "")


def parse_line_reports(payload: dict, at: datetime) -> list[dict]:
    """Normalize one Navitia line_reports response into Disruption dicts active at `at`."""
    found = {}
    for impact in payload.get("disruptions", []):
        if "Ascenseur" in impact.get("tags", []):
            continue  # elevator outages do not change train service
        period = next((p for p in impact.get("application_periods", [])
                       if _parse(p["begin"]) <= at <= _parse(p["end"])), None)
        if period is None:
            continue
        effect = impact["severity"]["effect"]
        for obj in impact.get("impacted_objects", []):
            target = obj["pt_object"]
            if target["embedded_type"] == "line":
                line = target["line"]["code"]
                section = obj.get("impacted_section")
                from_area = section["from"]["stop_area"] if section else None
                to_area = section["to"]["stop_area"] if section else None
            elif target["embedded_type"] == "stop_point":  # closed or disturbed stop: line is in the title
                match = LINE_IN_TITLE.search(_title(impact))
                if not match:
                    continue
                line = match.group(1).upper().replace(" ", "")
                from_area = to_area = target["stop_point"].get("stop_area") or {"name": target["name"], "id": ""}
            else:
                continue
            row = {
                "line": line,
                "from_station": from_area["name"] if from_area else "",
                "to_station": to_area["name"] if to_area else "",
                "from_station_id": _station_id(from_area["id"]) if from_area else None,
                "to_station_id": _station_id(to_area["id"]) if to_area else None,
                "source": "prim",
                "start_ts": _parse(period["begin"]),
                "end_ts": _parse(period["end"]),
                "severity": effect.lower(),
                "message": _title(impact),
            }
            found[(line, row["from_station"], row["to_station"], row["start_ts"])] = row
    return list(found.values())


def fetch_prim_disruptions(at: datetime) -> list[dict]:
    """Call PRIM for every metro/RER line report. Returns [] when the call fails."""
    rows = []
    with span("sources.prim_disruptions", input={"at": at.isoformat()}) as obs:
        try:
            for mode in MODES:
                response = httpx.get(f"{BASE_URL}/{mode}/line_reports", params={"count": 100},
                                     headers={"apikey": config.PRIM_API_KEY}, timeout=15)
                response.raise_for_status()
                rows += parse_line_reports(response.json(), at)
        except Exception as error:
            if obs is not None:
                obs.update(level="WARNING", status_message=f"PRIM unavailable: {error}")
            return []
        if obs is not None:
            obs.update(output={"count": len(rows)})
    return rows


def store_prim_disruptions(rows: list[dict]) -> None:
    """Insert live rows not yet stored (same ts, line, stations). Best effort."""
    if not rows:
        return
    try:
        from common.clickhouse import get_client, query_df

        known = query_df("SELECT ts, line, from_station, to_station FROM disruptions WHERE source = 'prim'")
        # ClickHouse stores UTC: send Paris-aware datetimes and compare in naive UTC
        seen = {(r.ts.to_pydatetime(), r.line, r.from_station, r.to_station) for r in known.itertuples()}
        new = []
        for r in rows:
            start = r["start_ts"].replace(tzinfo=PARIS)
            key = (start.astimezone(timezone.utc).replace(tzinfo=None), r["line"], r["from_station"], r["to_station"])
            if key not in seen:
                seen.add(key)
                new.append([start, r["line"], r["from_station"], r["to_station"], "prim"])
        if new:
            get_client().insert("disruptions", new, column_names=["ts", "line", "from_station", "to_station", "source"])
    except Exception:
        pass


def injected_disruptions(at: datetime) -> list[dict]:
    """Incidents injected for the demo, read back from ClickHouse."""
    try:
        from common.clickhouse import query_df

        df = query_df(
            "SELECT ts, line, from_station, to_station FROM disruptions WHERE source = 'injected' "
            "AND ts BETWEEN {lo:DateTime} AND {hi:DateTime} ORDER BY ts",
            parameters={"lo": at - INJECTED_WINDOW[0], "hi": at + INJECTED_WINDOW[1]})
    except Exception:
        return []
    return [{"line": r.line, "from_station": r.from_station, "to_station": r.to_station,
             "source": "injected", "start_ts": r.ts.to_pydatetime()} for r in df.itertuples()]


def active_disruptions(at: datetime) -> list[dict]:
    """Returns disruptions active at the given time (line, from/to station, source).

    Live PRIM messages are real-time only: they are valid for the current day's operation.
    """
    with span("sources.active_disruptions", input={"at": at.isoformat()}) as obs:
        live = fetch_prim_disruptions(at)
        store_prim_disruptions(live)
        result = live + injected_disruptions(at)
        if obs is not None:
            obs.update(output={"prim": len(live), "total": len(result)})
    return result
