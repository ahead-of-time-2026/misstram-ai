"""Load IDFM rail validations into ClickHouse, then aggregate per station and day in SQL.

Station key: the IDFM "zone de correspondance" id. The files name it ID_REFA_LDA (2022),
lda (2022 S2), ID_ZDC / ida (2023 onwards); we read whichever exists and store it as
`station_id` (the same value as `id_ref_zdc` in the station location dataset).
"""
from pathlib import Path

import pandas as pd

from common.clickhouse import get_client
from ingest.files import (DATA_DIR, RAW_DIR, first_column, insert_chunks, read_table,
                          to_date, to_station_id)

KEY_COLUMNS = ["id_zdc", "ida", "lda", "id_refa_lda"]

# nb_vald is kept raw. A readable value is digits with optional thousand separators
# ("1 020", "251.0" in 2026 files, with space, no-break space or narrow no-break space); anything else
# ("Moins de 5", "?", empty) is a masked value counted as 0 entries and flagged.
AGGREGATE_SQL = r"""
INSERT INTO ridership_daily
SELECT
    station_id,
    trimBoth(anyLast(station_name)) AS station_name,
    day,
    sum(if(readable, toUInt64OrZero(replaceRegexpAll(nb_vald, '[^0-9]', '')), 0)) AS entries,
    toUInt16(countIf(NOT readable)) AS masked_rows
FROM
(
    SELECT station_id, station_name, day, replaceRegexpOne(nb_vald, '\\.0$', '') AS nb_vald,
           match(replaceRegexpOne(nb_vald, '\\.0$', ''), '^[0-9][0-9 \\x{a0}\\x{202f}]*$') AS readable
    FROM ridership_raw
)
GROUP BY station_id, day
"""


def source_files() -> list[Path]:
    """Daily-validation files: yearly archives (data/raw) and 2026 quarterly CSVs (data/)."""
    raw = [p for p in RAW_DIR.rglob("*") if "NB_FER" in p.name and p.suffix in {".txt", ".xlsx"}]
    quarterly = list(DATA_DIR.glob("valid-*.csv"))
    return sorted(raw + quarterly)


def load_file(path: Path) -> int:
    """Replace one source file in ridership_raw (re-runnable) and return the row count."""
    df = read_table(path)
    key = first_column(df, KEY_COLUMNS)
    out = pd.DataFrame({
        "day": to_date(df[first_column(df, ["jour", "date"])]),
        "station_id": to_station_id(df[key]),
        "station_name": df["libelle_arret"].str.strip(),
        "code_stif_res": df["code_stif_res"].str.strip(),
        "code_stif_arret": df["code_stif_arret"].str.strip(),
        "categorie_titre": df["categorie_titre"].str.strip(),
        "nb_vald": df["nb_vald"].str.strip(),
        "source_file": path.name,
    })
    bad = out["day"].isna() | out["station_id"].isna()
    if bad.any():
        print(f"  {path.name}: dropped {bad.sum()} rows without a valid day or station id")
    out = out[~bad].astype({"station_id": "uint32"})
    get_client().command(
        "ALTER TABLE ridership_raw DELETE WHERE source_file = {f:String} SETTINGS mutations_sync = 2",
        parameters={"f": path.name},
    )
    return insert_chunks("ridership_raw", out)


def aggregate() -> None:
    """Rebuild ridership_daily from ridership_raw, entirely in SQL."""
    client = get_client()
    client.command("TRUNCATE TABLE ridership_daily")
    client.command(AGGREGATE_SQL)


def run() -> None:
    for path in source_files():
        print(f"{path.name}: {load_file(path):,} raw rows")
    aggregate()
    rows, stations, first, last = get_client().query(
        "SELECT count(), uniqExact(station_id), min(day), max(day) FROM ridership_daily"
    ).first_row
    print(f"ridership_daily: {rows:,} rows, {stations} stations, {first} -> {last}")
