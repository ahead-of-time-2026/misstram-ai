"""Upcoming events at the big venues, from "Que faire à Paris" (opendata.paris.fr)."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

from common import config

API_URL = "https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/que-faire-a-paris-/records"
PARIS_TZ = ZoneInfo("Europe/Paris")
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Venue name -> words looked for in the event address or title.
VENUE_KEYWORDS = {
    "Parc des Princes": ["parc des princes"],
    "Stade de France": ["stade de france"],
    "Accor Arena": ["accor arena", "bercy arena"],
    "Paris La Défense Arena": ["défense arena", "defense arena"],
    "Roland-Garros": ["roland-garros", "roland garros"],
}


def _match_venue(address: str, title: str) -> str | None:
    text = f"{address} {title}".lower()
    for venue, words in VENUE_KEYWORDS.items():
        if any(w in text for w in words):
            return venue
    return None


def _venue_station_ids(venue: str) -> list[str]:
    """Station ids linked to the venue (table `venue_stations`); empty when ClickHouse is not configured."""
    if not config.CLICKHOUSE_HOST or config.USE_STUBS:
        return []
    from common.clickhouse import query_df

    df = query_df("SELECT station_id FROM venue_stations WHERE venue = {venue:String}", {"venue": venue})
    return df["station_id"].astype(str).tolist()


def fetch_upcoming(start: date, end: date) -> list[dict]:
    """Events starting between two days (inclusive, Paris time) at the known venues."""
    window_start = datetime.combine(start, time.min, PARIS_TZ).isoformat()
    window_end = datetime.combine(end + timedelta(days=1), time.min, PARIS_TZ).isoformat()
    keywords = [w for words in VENUE_KEYWORDS.values() for w in words]
    like = " or ".join(f'address_name like "%{w}%" or title like "%{w}%"' for w in keywords)
    params = {
        "where": f'date_start >= "{window_start}" and date_start < "{window_end}" and ({like})',
        "select": "title,date_start,date_end,address_name",
        "order_by": "date_start",
        "limit": 100,
    }
    response = httpx.get(API_URL, params=params, timeout=30)
    response.raise_for_status()
    events = []
    for row in response.json()["results"]:
        venue = _match_venue(row.get("address_name") or "", row["title"])
        if venue is None:
            continue
        events.append({
            "venue": venue,
            "title": row["title"],
            "start_ts": datetime.fromisoformat(row["date_start"]).astimezone(PARIS_TZ).isoformat(timespec="minutes"),
            "end_ts": datetime.fromisoformat(row["date_end"]).astimezone(PARIS_TZ).isoformat(timespec="minutes"),
            "size": None,  # the source gives no attendance
            "station_ids": _venue_station_ids(venue),
        })
    return events


def upcoming_events(day: date) -> list[dict]:
    """Returns events of the day: venue, end_ts, size, station_ids."""
    return fetch_upcoming(day, day)


def load_upcoming(days: int = 60) -> int:
    """Fill `events_upcoming` with the events of the next days. Returns the row count."""
    from common.clickhouse import get_client, insert_df

    events = fetch_upcoming(date.today(), date.today() + timedelta(days=days))
    df = pd.DataFrame(events, columns=["venue", "title", "start_ts", "end_ts", "size", "station_ids"])
    df["start_ts"] = pd.to_datetime(df["start_ts"], utc=True).dt.tz_convert(None)
    df["end_ts"] = pd.to_datetime(df["end_ts"], utc=True).dt.tz_convert(None)
    get_client().command("TRUNCATE TABLE IF EXISTS events_upcoming")
    insert_df("events_upcoming", df)
    return len(df)


def load_history() -> int:
    """Fill `events_history` from data/events_history.csv. Returns the row count."""
    from common.clickhouse import get_client, insert_df

    df = pd.read_csv(DATA_DIR / "events_history.csv", dtype={"start": str, "end": str})
    # Events without a source start time are placed at midnight: only their day is used.
    start = pd.to_datetime(df["date"] + " " + df["start"].fillna("00:00"))
    end = pd.to_datetime(df["date"] + " " + df["end"].fillna(df["start"]).fillna("00:00"))
    out = pd.DataFrame({
        "event_id": df["venue"].str.lower().str.replace(" ", "-") + "-" + df["date"],
        "venue": df["venue"],
        "title": df["title"],
        "start_ts": start,
        "end_ts": end,
        "size": df["size"].astype("UInt32"),
        "station_ids": [[] for _ in range(len(df))],
        "source_url": df["source_url"],
    })
    get_client().command("TRUNCATE TABLE IF EXISTS events_history")
    insert_df("events_history", out)
    return len(out)


def load_strike_days() -> int:
    """Fill `strike_days` from data/strike_days.csv. Returns the row count."""
    from common.clickhouse import get_client, insert_df

    df = pd.read_csv(DATA_DIR / "strike_days.csv").fillna("")
    df["day"] = pd.to_datetime(df["date"]).dt.date
    out = df[["day", "scope", "description", "confidence", "source_url", "note"]]
    get_client().command("TRUNCATE TABLE IF EXISTS strike_days")
    insert_df("strike_days", out)
    return len(out)


if __name__ == "__main__":
    print(f"events_upcoming rows loaded: {load_upcoming()}")
    print(f"events_history rows loaded: {load_history()}")
    print(f"strike_days rows loaded: {load_strike_days()}")
