"""Disruption redistribution (rule-based scenario, not a Timestral forecast).

A disrupted line segment sends its Timestral-forecast hourly load to other lines at nearby stations. The SQL lives
in sql/004_redistribution.sql (two parameterised views); this module runs it, stores the result in `forecasts`
with source='disruption', and reports the redirected travelers per station.
"""
import json
import re
import unicodedata
from pathlib import Path

import pandas as pd

from common import clickhouse

RADIUS_M = 600.0
SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "004_redistribution.sql"
FORECAST_COLUMNS = [
    "run_id", "model_size", "covariates_used", "source", "station_id", "target_day", "target_hour", "horizon",
    "q01", "q05", "q10", "q15", "q20", "q25", "q30", "q35", "q40", "q45", "q50",
    "q55", "q60", "q65", "q70", "q75", "q80", "q85", "q90", "q95", "q99",
]
# Index of a quantile level inside the 21-value `moved` arrays (q01, q05, q10 ... q95, q99).
Q50, Q90 = 10, 18
# A redistributed scenario is shown with the q05-q95 band (q10-q90 for a normal Timestral forecast).
BAND = ("q05", "q95")


def create_views(client=None) -> None:
    """Create or replace the SQL views (idempotent)."""
    client = client or clickhouse.get_client()
    text = "\n".join(line for line in SQL_FILE.read_text().splitlines() if not line.lstrip().startswith("--"))
    for statement in (s.strip() for s in text.split(";")):
        if statement:
            client.command(statement)


def normalize_name(name: str, drop_parentheses: bool = False) -> str:
    """Comparable form of a station name: no accents, no case, no punctuation.

    'République (Paris)' -> 'republique paris', or 'republique' with drop_parentheses (the agents append the city).
    """
    text = str(name)
    if drop_parentheses:
        text = re.sub(r"\([^)]*\)", " ", text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return text.strip()


def match_station(value: str, stations) -> int | None:
    """Station id for a free-text name among (station_id, name) pairs, or None.

    Tried in order: exact name, exact name once parentheses are dropped on both sides, then the shortest name that
    contains the query. All comparisons ignore accents, case and punctuation.
    """
    full = normalize_name(value)
    bare = normalize_name(value, drop_parentheses=True)
    if not bare:
        return None
    rows = [(int(sid), normalize_name(name), normalize_name(name, drop_parentheses=True)) for sid, name in stations]
    for sid, name_full, _ in rows:
        if name_full == full:
            return sid
    for sid, _, name_bare in rows:
        if name_bare == bare:
            return sid
    pattern = re.compile(rf"(^| ){re.escape(bare)}( |$)")
    contained = [(len(name_full), sid) for sid, name_full, _ in rows if pattern.search(name_full)]
    return min(contained)[1] if contained else None


def _station_id(client, value) -> int:
    """Accept a station id or a station name (the demo endpoint sends names); 0 means 'whole line'."""
    if value in (None, "", 0, "0"):
        return 0
    if str(value).isdigit():
        return int(value)
    df = client.query_df("SELECT station_id, name FROM stations")
    station_id = match_station(str(value), zip(df.station_id, df.name))
    if station_id is None:
        raise ValueError(f"Unknown station: {value!r}")
    return station_id


def _line_label(client, line) -> str:
    """Match the label used in stations.lines ('METRO 9', 'RER A', 'TRAM 1'); a bare '9' means 'METRO 9'."""
    line = str(line).strip()
    df = client.query_df(
        "SELECT DISTINCT arrayJoin(lines) AS l FROM stations WHERE l IN ({a:String}, {b:String}) ORDER BY l",
        parameters={"a": line, "b": f"METRO {line}"})
    if df.empty:
        raise ValueError(f"No station serves line {line!r}")
    return line if line in set(df.l) else str(df.l.iloc[0])


def _params(client, run_id: str, disruption: dict, radius_m: float) -> dict:
    return {
        "run_id": run_id,
        "line": _line_label(client, disruption["line"]),
        "from_station": _station_id(client, disruption.get("from_station")),
        "to_station": _station_id(client, disruption.get("to_station")),
        "radius_m": float(radius_m),
    }


def _call(view: str) -> str:
    return (f"SELECT * FROM {view}(run_id = {{run_id:String}}, line = {{line:String}}, "
            "from_station = {from_station:UInt32}, to_station = {to_station:UInt32}, radius_m = {radius_m:Float64})")


def redirected_travelers(flows: pd.DataFrame) -> pd.DataFrame:
    """Redirected travelers per receiving station and hour, taken from the moved Timestral quantiles.

    Columns: station_id, target_day, target_hour, redirected_q50, redirected_q90, from_stations.
    Same-station transfers are excluded (they add no entries at the station). Used by the operator proposals and
    by the Waze-effect cap.
    """
    columns = ["station_id", "target_day", "target_hour", "redirected_q50", "redirected_q90", "from_stations"]
    if flows.empty:
        return pd.DataFrame(columns=columns)
    nearby = flows[flows["kind"] == "nearby"]
    rows = []
    for (dst, day, hour), grp in nearby.groupby(["dst", "target_day", "target_hour"]):
        rows.append({
            "station_id": int(dst), "target_day": day, "target_hour": int(hour),
            "redirected_q50": float(sum(m[Q50] for m in grp["moved"])),
            "redirected_q90": float(sum(m[Q90] for m in grp["moved"])),
            "from_stations": sorted(int(s) for s in grp["src"]),
        })
    return pd.DataFrame(rows, columns=columns)


def apply_disruption(run_id: str, disruption: dict, radius_m: float = RADIUS_M, client=None) -> pd.DataFrame:
    """Redistribute a disrupted segment's Timestral load; write rows with source='disruption' to `forecasts`.

    `disruption`: {"line": "9", "from_station": id or name or 0, "to_station": id or name or 0}.
    Returns the adjusted forecasts (forecasts-table columns); `.attrs["redirected"]` holds the redirected travelers
    per station (see `redirected_travelers`), also stored in `agent_outputs` (agent='disruption').
    Calling it twice for the same run adds a second set of rows: readers take the latest `created_at`.
    """
    client = client or clickhouse.get_client()
    params = _params(client, run_id, disruption, radius_m)
    adjusted = client.query_df(_call("redistribution_adjusted"), parameters=params).reindex(columns=FORECAST_COLUMNS)
    flows = client.query_df(_call("redistribution_flows"), parameters=params)
    if not adjusted.empty:
        client.insert_df("forecasts", adjusted)
    redirected = redirected_travelers(flows)
    payload = {
        "scenario": "rule-based redistribution (not a Timestral forecast)",
        "disruption": {k: params[k] for k in ("line", "from_station", "to_station")},
        "radius_m": params["radius_m"], "band": list(BAND),
        "redirected": json.loads(redirected.to_json(orient="records", date_format="iso")),
    }
    client.insert("agent_outputs", [[run_id, "disruption", json.dumps(payload)]],
                  column_names=["run_id", "agent", "payload"])
    adjusted.attrs["redirected"] = redirected
    return adjusted
