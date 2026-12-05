"""Load hourly profiles (share of a day's entries per hour and day type)."""
from pathlib import Path

import pandas as pd

from common.clickhouse import get_client
from ingest.files import (DATA_DIR, RAW_DIR, first_column, insert_chunks, quarter_from_name,
                          read_table, to_station_id)
from ingest.ridership import KEY_COLUMNS

# The quarterly CSVs downloaded from the API carry no year in their name.
# Assumption (to verify against the portal): they are the latest quarters, 2026 Q1 and Q2.
API_FILES = {"profiles-1er.csv": "2026Q1", "profiles-2eme.csv": "2026Q2"}


def source_files() -> list[tuple[Path, str]]:
    """(file, quarter label) for the 2025 archive quarters and the 2026 API quarters."""
    files = []
    for path in sorted(RAW_DIR.rglob("*PROFIL_FER.xlsx")):
        quarter = quarter_from_name(path.name)
        if quarter:
            files.append((path, quarter))
    files += [(DATA_DIR / name, q) for name, q in API_FILES.items() if (DATA_DIR / name).exists()]
    return files


def load_file(path: Path, quarter: str) -> int:
    df = read_table(path)
    key = first_column(df, KEY_COLUMNS)
    share = first_column(df, ["pourcentage_validations", "pourc_validations"])
    hour_from = df["trnc_horr_60"].str.extract(r"^(\d+)H")[0]
    out = pd.DataFrame({
        "station_id": to_station_id(df[key]),
        "quarter": quarter,
        "day_type": df["cat_jour"].str.strip(),
        "hour": pd.to_numeric(hour_from, errors="coerce"),
        # "5,40" or "5.4" percent -> fraction of the day
        "share": pd.to_numeric(df[share].str.replace(",", ".", regex=False), errors="coerce") / 100,
    })
    out = out.dropna().astype({"station_id": "uint32", "hour": "uint8", "share": "float32"})
    get_client().command(
        "ALTER TABLE hourly_profile DELETE WHERE quarter = {q:String} SETTINGS mutations_sync = 2",
        parameters={"q": quarter},
    )
    return insert_chunks("hourly_profile", out)


def run() -> None:
    for path, quarter in source_files():
        print(f"{path.name} ({quarter}): {load_file(path, quarter):,} rows")
    rows, stations = get_client().query(
        "SELECT count(), uniqExact(station_id) FROM hourly_profile").first_row
    print(f"hourly_profile: {rows:,} rows, {stations} stations")
