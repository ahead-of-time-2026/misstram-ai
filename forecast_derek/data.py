"""Daily entries per station.

Source order:
1. ClickHouse `ridership_daily` (Greg's ingest, 2015 → 2026) when the table exists.
2. Otherwise the IDFM open-data API directly. It only serves the four latest quarters
   (Q3 2025 → Q2 2026), so this is a fallback to keep working until the ingest lands.
   Each station is cached in data/ so a demo also works offline.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

import pandas as pd
from langfuse import get_client, observe

from . import db
from .config import DATA_DIR

IDFM_API = "https://data.iledefrance-mobilites.fr/api/explore/v2.1/catalog/datasets"
QUARTERLY_DATASETS = [
    "validations-reseau-ferre-nombre-validations-par-jour-3eme-trimestre",  # Q3 2025
    "validations-reseau-ferre-nombre-validations-par-jour-4eme-trimestre",  # Q4 2025
    "validations-reseau-ferre-nombre-validations-par-jour-1er-trimestre",  # Q1 2026
    "validations-reseau-ferre-nombre-validations-par-jour-2eme-trimestre",  # Q2 2026
]


def load_daily(station_ids: list[str]) -> pd.DataFrame:
    """Daily entries as a frame indexed by day (regular daily index), one column per station id.

    Days with no data are NaN, which Timestral reads as missing values.
    """
    if db.has_table("ridership_daily"):
        long = db.query_df(
            """
            SELECT toString(station_id) AS station_id, toDate(day) AS day, sum(entries) AS entries
            FROM ridership_daily
            WHERE toString(station_id) IN {ids:Array(String)}
            GROUP BY station_id, day
            ORDER BY station_id, day
            """,
            parameters={"ids": list(station_ids)},
        )
    else:
        long = pd.concat([_station_from_idfm_api(s) for s in station_ids], ignore_index=True)

    wide = long.pivot_table(index="day", columns="station_id", values="entries", aggfunc="sum")
    wide.index = pd.to_datetime(wide.index)
    full_range = pd.date_range(wide.index.min(), wide.index.max(), freq="D")
    wide = wide.reindex(full_range).reindex(columns=list(station_ids))
    wide.index.name = "day"
    return wide.astype(float)


@observe(name="idfm.daily_entries", as_type="tool", capture_input=False, capture_output=False)
def _station_from_idfm_api(station_id: str) -> pd.DataFrame:
    """Daily entries for one station from the IDFM quarterly datasets (summed over ticket types)."""
    cache = DATA_DIR / "idfm_daily" / f"{station_id}.csv"
    source = "local cache of the IDFM API"
    if cache.exists():
        frame = pd.read_csv(cache, dtype={"station_id": str}, parse_dates=["day"])
    else:
        source = "IDFM API"
        frames = [_quarter_from_idfm_api(dataset, station_id) for dataset in QUARTERLY_DATASETS]
        frame = pd.concat(frames, ignore_index=True).sort_values("day")
        frame["station_id"] = station_id
        cache.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(cache, index=False)
    get_client().update_current_span(
        input={"station_id": station_id, "datasets": QUARTERLY_DATASETS},
        output={"source": source, "days": len(frame), "first": str(frame["day"].min().date()),
                "last": str(frame["day"].max().date())},
    )
    return frame


def _quarter_from_idfm_api(dataset: str, station_id: str) -> pd.DataFrame:
    # The id column is `id_zdc` in most quarters and `ida` in Q1 2026, stored as text or as a number.
    for field in ("id_zdc", "ida"):
        for value in (station_id, f'"{station_id}"'):
            params = {
                "select": "jour, sum(nb_vald) AS entries",
                "where": f"{field} = {value}",
                "group_by": "jour",
                "order_by": "jour",
                "limit": 100,  # a quarter has at most 92 days
            }
            url = f"{IDFM_API}/{dataset}/records?{urllib.parse.urlencode(params)}"
            try:
                with urllib.request.urlopen(url, timeout=60) as response:
                    rows = json.load(response).get("results", [])
            except Exception:  # unknown field or wrong type for this quarter: try the next form
                continue
            if rows:
                frame = pd.DataFrame(rows)
                frame["day"] = pd.to_datetime(frame["jour"].str[:10])
                return frame[["day", "entries"]]
    raise RuntimeError(f"No rows for station {station_id} in {dataset}")
