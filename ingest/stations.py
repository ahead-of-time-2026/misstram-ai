"""Station coordinates and lines from the IDFM station location dataset."""
import httpx
import pandas as pd

from common.clickhouse import get_client

URL = ("https://data.iledefrance-mobilites.fr/api/explore/v2.1/catalog/datasets/"
       "emplacement-des-gares-idf-data-generalisee/exports/json")


def fetch() -> list[dict]:
    response = httpx.get(URL, timeout=60, follow_redirects=True)
    response.raise_for_status()
    return response.json()


def build(records: list[dict]) -> pd.DataFrame:
    """One row per zone de correspondance: mean position, union of the lines served."""
    rows = []
    for r in records:
        if r.get("id_ref_zdc") is None or not r.get("geo_point_2d"):
            continue
        # res_com is e.g. "METRO 9" or "TRAIN L / RER A"
        lines = [part.strip() for part in (r.get("res_com") or "").split("/") if part.strip()]
        rows.append({
            "station_id": int(r["id_ref_zdc"]),
            "name": r.get("nom_zdc") or r.get("nom_long") or "",
            "lat": r["geo_point_2d"]["lat"],
            "lon": r["geo_point_2d"]["lon"],
            "lines": lines,
        })
    df = pd.DataFrame(rows)
    return df.groupby("station_id", as_index=False).agg(
        name=("name", "first"), lat=("lat", "mean"), lon=("lon", "mean"),
        lines=("lines", lambda s: sorted({line for lst in s for line in lst})),
    )


def match_report() -> str:
    """Join rate between ridership station ids and stations, by station and by entries."""
    sql = """
    SELECT count() AS ridership_stations,
           countIf(s.station_id != 0) AS matched,
           sum(r.entries) AS entries,
           sumIf(r.entries, s.station_id != 0) AS matched_entries
    FROM (SELECT station_id, sum(entries) AS entries FROM ridership_daily GROUP BY station_id) r
    LEFT JOIN stations s ON s.station_id = r.station_id
    """
    n, matched, entries, matched_entries = get_client().query(sql).first_row
    return (f"join ridership x stations: {matched}/{n} stations ({matched / n:.1%}), "
            f"{matched_entries / entries:.1%} of entries")


def run() -> None:
    df = build(fetch())
    client = get_client()
    client.command("TRUNCATE TABLE stations")
    client.insert_df("stations", df)
    print(f"stations: {len(df)} rows")
