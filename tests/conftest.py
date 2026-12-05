"""Shared fixtures: an embedded chdb engine that runs the real sql/*.sql files, offline."""
import re
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SQL_DIR = ROOT / "sql"
_PARAM = re.compile(r"\{(\w+):([^}]+)\}")


def sql_statements(name: str) -> list[str]:
    lines = [ln for ln in (SQL_DIR / name).read_text().splitlines() if not ln.lstrip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def _literal(value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_literal(v) for v in value) + "]"
    if isinstance(value, (date, datetime)):
        return f"'{value.isoformat()}'"
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def bind(sql: str, parameters: dict | None) -> str:
    """Substitute ClickHouse {name:Type} placeholders by literals (chdb has no client-side binding)."""
    if parameters is None:  # DDL: keep placeholders (parameterised views)
        return sql

    def repl(m):
        name, typ = m.group(1), m.group(2)
        lit = _literal(parameters[name])
        return f"CAST({lit} AS {typ})"

    return _PARAM.sub(repl, sql)


class ChdbClient:
    """The slice of clickhouse_connect's client used by the backend, on top of chdb."""

    def __init__(self):
        from chdb import session

        self.session = session.Session()
        self.inserted = []

    def command(self, sql: str, parameters=None, **_):
        self.session.query(bind(sql, parameters))

    def query_df(self, sql: str, parameters=None) -> pd.DataFrame:
        from chdb import query as _q  # noqa: F401

        res = self.session.query(bind(sql, parameters), "Parquet")
        data = res.bytes()
        if not data:
            return pd.DataFrame()
        import io

        return pd.read_parquet(io.BytesIO(data))

    def rows(self, sql: str, parameters=None) -> list[tuple]:
        df = self.query_df(sql, parameters)
        return list(df.itertuples(index=False, name=None))

    def insert_df(self, table: str, df: pd.DataFrame):
        cols = ", ".join(df.columns)
        values = []
        for row in df.itertuples(index=False, name=None):
            values.append("(" + ", ".join("NULL" if _isnull(v) else _literal(_py(v)) for v in row) + ")")
        if values:
            self.session.query(f"INSERT INTO {table} ({cols}) VALUES " + ", ".join(values))

    def insert(self, table: str, rows, column_names):
        self.insert_df(table, pd.DataFrame(rows, columns=column_names))


def _isnull(v) -> bool:
    if isinstance(v, (list, tuple)):
        return False
    return v is None or (not hasattr(v, "__len__") and pd.isna(v))


def _py(v):
    if isinstance(v, bytes):
        return v.decode()
    if hasattr(v, "item") and not hasattr(v, "__len__"):
        v = v.item()
    if hasattr(v, "tolist"):
        v = v.tolist()
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime().replace(tzinfo=None).isoformat(sep=" ")
    return v


@pytest.fixture
def ch():
    """Fresh chdb database with the real schema (001) loaded."""
    client = ChdbClient()
    for statement in sql_statements("001_schema.sql"):
        client.command(statement)
    return client


@pytest.fixture
def ch_views(ch):
    """Schema plus the views of 002, 003 and 004."""
    for name in ("002_covariates.sql", "003_hourly.sql", "004_redistribution.sql"):
        for statement in sql_statements(name):
            ch.command(statement)
    return ch
