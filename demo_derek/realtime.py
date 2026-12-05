"""Near-real-time check in ClickHouse: is today running inside the Timestral range, hour by hour?

1. Live validations land in `validations_live` (here: a replay of a real day; in production, the gates' stream).
2. The materialized view `live_station_hour_mv` sums them per station and hour at insert time.
3. One SQL query compares the entries so far with the forecast scaled by the IDFM hourly profile
   (q10, q50, q90 × share of a normal day's entries before this hour) for the baseline and the signal forecasts.
   "above q90" means the day is running hotter than the forecast range: the agent re-plans or alerts the operator.

The replay spreads the real day's total over the IDFM hourly profile of its day type. On an event day, the
volume above a normal day is placed at 22:00 and 23:00, when the crowd leaves the venue (an assumption: IDFM open
data has no hourly counts per day).
"""

from __future__ import annotations

import time
import uuid
from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from langfuse import get_client, observe

from forecast_derek import db
from forecast_derek.config import DATA_DIR
from forecast_derek.covariates import bank_holidays

PROFILE_FILES = {1: "profils-1er-trimestre.csv", 2: "profils-2eme-trimestre.csv",
                 3: "profils-3eme-trimestre.csv", 4: "profils-4eme-trimestre.csv"}
EVENT_EXIT_HOURS = (22, 23)
PARIS = ZoneInfo("Europe/Paris")  # the column is DateTime('Europe/Paris'): naive times would be read as UTC

NOWCAST_SQL = """
SELECT
    f.purpose AS forecast,
    f.station_id AS station_id,
    f.station_name AS station,
    live.entries AS entries_so_far,
    round(f.q10 * prof.share_so_far) AS q10_so_far,
    round(f.q50 * prof.share_so_far) AS q50_so_far,
    round(f.q90 * prof.share_so_far) AS q90_so_far,
    if(prof.share_so_far > 0, round(live.entries / prof.share_so_far), NULL) AS projected_day,
    multiIf(live.entries > f.q90 * prof.share_so_far, 'above q90',
            live.entries < f.q10 * prof.share_so_far, 'below q10', 'inside q10-q90') AS status
FROM forecasts AS f
INNER JOIN
(
    SELECT station_id, sum(entries) AS entries
    FROM live_station_hour
    WHERE feed = {feed:String} AND day = {day:Date} AND hour < {hour:UInt8}
    GROUP BY station_id
) AS live ON live.station_id = f.station_id
INNER JOIN
(
    SELECT station_id, sum(share) AS share_so_far
    FROM hourly_profile_derek
    WHERE quarter = {quarter:UInt8} AND day_type = {day_type:String} AND hour < {hour:UInt8}
    GROUP BY station_id
) AS prof ON prof.station_id = f.station_id
WHERE f.run_id = {run_id:String} AND f.target_day = {day:Date}
ORDER BY f.purpose, f.station_name
"""


def day_type(day: date) -> str:
    """IDFM day types: DIJFP Sunday or bank holiday, SAHV Saturday, JOHV weekday (school holidays not modelled)."""
    if day.weekday() == 6 or day in bank_holidays(day.year):
        return "DIJFP"
    return "SAHV" if day.weekday() == 5 else "JOHV"


def quarter(day: date) -> int:
    return (day.month - 1) // 3 + 1


@lru_cache(maxsize=8)
def _profile_file(q: int) -> pd.DataFrame:
    frame = pd.read_csv(DATA_DIR / "raw" / "idfm" / "profils" / PROFILE_FILES[q], sep=";", encoding="utf-8-sig")
    frame = frame[frame["trnc_horr_60"] != "ND"].dropna(subset=["id_zdc"])
    frame["station_id"] = frame["id_zdc"].astype(int).astype(str)
    frame["hour"] = frame["trnc_horr_60"].str.split("H").str[0].astype(int)
    return frame


def hourly_profile(station_ids: list[str], q: int) -> pd.DataFrame:
    """Share of a day's entries per hour, by station and day type (the station's stops averaged, then normalised)."""
    frame = _profile_file(q)
    frame = frame[frame["station_id"].isin(station_ids)]
    shares = frame.groupby(["station_id", "cat_jour", "hour"])["pourcentage_validations"].mean().reset_index()
    shares["share"] = shares["pourcentage_validations"] / shares.groupby(["station_id", "cat_jour"])[
        "pourcentage_validations"].transform("sum")
    return shares.rename(columns={"cat_jour": "day_type"}).assign(quarter=q)[
        ["station_id", "quarter", "day_type", "hour", "share"]]


def ensure_tables(station_ids: list[str], q: int) -> None:
    """Create the live tables and load the hourly profiles of these stations for this quarter (once)."""
    db.run_sql_file("sql_derek/realtime.sql")
    loaded = db.query_df(
        "SELECT DISTINCT station_id FROM hourly_profile_derek WHERE quarter = {q:UInt8}", parameters={"q": q})
    missing = sorted(set(station_ids) - (set(loaded["station_id"]) if not loaded.empty else set()))
    if missing:
        db.insert_df("hourly_profile_derek", hourly_profile(missing, q))


def replay_rows(run: dict, day: date, until_hour: int, profile: pd.DataFrame) -> pd.DataFrame:
    """The real day, hour by hour, up to `until_hour` (exclusive), as rows for `validations_live`."""
    baseline = run["baseline"]
    is_event_day = run["signal"]["kind"] == "event" and str(day) in run["plan"]["signal_days"]
    rows = []
    for station_id in dict.fromkeys(baseline["station_id"]):
        total = run["history"][station_id].get(pd.Timestamp(day), np.nan)
        if pd.isna(total):
            continue
        normal = float(baseline[(baseline["station_id"] == station_id)
                                & (baseline["target_day"] == day)]["normal_entries"].iloc[0])
        shares = profile[profile["station_id"] == station_id].set_index("hour")["share"]
        usual = min(total, normal) if is_event_day else total
        extra = total - usual
        for hour in range(until_hour):
            entries = usual * shares.get(hour, 0.0)
            if hour in EVENT_EXIT_HOURS:
                entries += extra / len(EVENT_EXIT_HOURS)
            if entries >= 1:
                rows.append({"ts": datetime(day.year, day.month, day.day, hour, 30, tzinfo=PARIS),
                             "station_id": station_id, "entries": int(round(entries))})
    return pd.DataFrame(rows)


@observe(name="live.check", as_type="chain", capture_input=False, capture_output=False)
def live_check(run: dict, day: date, until_hour: int) -> dict:
    """Replay the real day up to `until_hour` into ClickHouse, then run the nowcast query against the run's forecasts."""
    station_ids = list(dict.fromkeys(run["baseline"]["station_id"]))
    q, kind_of_day = quarter(day), day_type(day)
    ensure_tables(station_ids, q)
    profile = db.query_df(
        "SELECT station_id, hour, share FROM hourly_profile_derek "
        "WHERE quarter = {q:UInt8} AND day_type = {t:String}", parameters={"q": q, "t": kind_of_day})
    feed = str(uuid.uuid4())
    rows = replay_rows(run, day, until_hour, profile)
    started = time.perf_counter()
    if not rows.empty:
        db.insert_df("validations_live", rows.assign(feed=feed)[["feed", "ts", "station_id", "entries"]])
    insert_ms = round((time.perf_counter() - started) * 1000)
    started = time.perf_counter()
    nowcast = db.query_df(NOWCAST_SQL, parameters={
        "feed": feed, "day": day, "hour": until_hour, "quarter": q, "day_type": kind_of_day, "run_id": run["run_id"]})
    query_ms = round((time.perf_counter() - started) * 1000)
    live = db.query_df(
        "SELECT station_id, hour, sum(entries) AS entries FROM live_station_hour "
        "WHERE feed = {feed:String} GROUP BY station_id, hour ORDER BY station_id, hour", parameters={"feed": feed})
    above = nowcast[nowcast["status"] == "above q90"]
    get_client().update_current_span(
        input={"run_id": run["run_id"], "day": str(day), "until_hour": until_hour, "day_type": kind_of_day},
        output={"rows_inserted": len(rows), "insert_ms": insert_ms, "query_ms": query_ms,
                "above_q90": above[["forecast", "station"]].to_dict("records")})
    get_client().flush()
    return {"feed": feed, "rows": len(rows), "insert_ms": insert_ms, "query_ms": query_ms, "nowcast": nowcast,
            "live": live, "profile": profile, "day_type": kind_of_day, "quarter": q, "sql": NOWCAST_SQL.strip()}
