"""Shared helpers: data folder, robust file reading and ClickHouse inserts."""
import io
import re
from pathlib import Path

import pandas as pd

from common.clickhouse import get_client

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
SCHEMA_FILE = ROOT / "sql" / "001_schema.sql"
CHUNK_ROWS = 500_000


def read_table(path: Path) -> pd.DataFrame:
    """Read a published IDFM file (csv, txt or xlsx) into a DataFrame of strings.

    The files change format between years: tab or semicolon separated, UTF-8,
    UTF-16 or Latin-1, upper or lower case headers. Column names come back lowercase.
    """
    if path.suffix.lower() == ".xlsx":
        df = pd.read_excel(path, dtype=str, engine="calamine").fillna("")
    else:
        raw = path.read_bytes()
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = raw.decode("utf-16")
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("latin-1")
        header = text.split("\n", 1)[0]
        sep = "\t" if "\t" in header else ";"
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)
    df.columns = [c.strip().lower() for c in df.columns]
    return df


def first_column(df: pd.DataFrame, names: list[str]) -> str:
    """Return the first column of `names` present in `df` (the key changes across years)."""
    for name in names:
        if name in df.columns:
            return name
    raise KeyError(f"none of {names} in columns {list(df.columns)}")


def to_station_id(series: pd.Series) -> pd.Series:
    """'71379.0' / '71379' / ' 71379 ' -> 71379; anything unreadable -> <NA>."""
    return pd.to_numeric(series.astype(str).str.strip(), errors="coerce").astype("Int64")


def to_date(series: pd.Series) -> pd.Series:
    """Parse dd/mm/yyyy, dd/mm/yy, yyyy-mm-dd (with or without time) into dates."""
    s = series.astype(str).str.strip()
    iso = s.str.match(r"^\d{4}-\d{2}-\d{2}")
    out = pd.to_datetime(s.where(iso).str[:10], format="%Y-%m-%d", errors="coerce")
    slash = s.str.match(r"^\d{2}/\d{2}/\d{4}$")
    out = out.fillna(pd.to_datetime(s.where(slash), format="%d/%m/%Y", errors="coerce"))
    short = s.str.match(r"^\d{2}/\d{2}/\d{2}$")
    out = out.fillna(pd.to_datetime(s.where(short), format="%d/%m/%y", errors="coerce"))
    return out.dt.date


def insert_chunks(table: str, df: pd.DataFrame) -> int:
    """Insert a DataFrame in chunks and return the row count."""
    client = get_client()
    for start in range(0, len(df), CHUNK_ROWS):
        client.insert_df(table, df.iloc[start:start + CHUNK_ROWS])
    return len(df)


def quarter_from_name(name: str) -> str | None:
    """'2025_T3_PROFIL_FER.xlsx' -> '2025Q3'."""
    m = re.search(r"(20\d{2})_T(\d)", name)
    return f"{m.group(1)}Q{m.group(2)}" if m else None
