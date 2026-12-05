"""ClickHouse access for the forecast, backtest and evals folders.

Reads and writes go through `query_df` / `insert_df`, which show up as spans in the current Langfuse trace
(rule 3: SQL queries are traced).
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd
from langfuse import get_client, observe

from .config import ROOT, env


def configured() -> bool:
    """True when .env (or the shell) points at a ClickHouse service."""
    return bool(env("CLICKHOUSE_HOST"))


@lru_cache(maxsize=1)
def client():
    """clickhouse-connect client for the ClickHouse service in .env."""
    import clickhouse_connect

    host = env("CLICKHOUSE_HOST", "")
    host = host.split("://")[-1].split("/")[0].split(":")[0]  # accept a pasted URL too
    return clickhouse_connect.get_client(
        host=host,
        port=int(env("CLICKHOUSE_PORT", "8443")),
        username=env("CLICKHOUSE_USER", "default"),
        password=env("CLICKHOUSE_PASSWORD", ""),
        database=env("CLICKHOUSE_DATABASE", "default"),
        secure=env("CLICKHOUSE_SECURE", "true").lower() in ("1", "true", "yes"),
    )


@observe(name="clickhouse.query", as_type="tool", capture_input=False, capture_output=False)
def query_df(sql: str, parameters: dict | None = None) -> pd.DataFrame:
    """Run a SELECT and return a DataFrame."""
    frame = client().query_df(sql, parameters=parameters or {})
    get_client().update_current_span(input={"sql": sql.strip(), "parameters": parameters}, output={"rows": len(frame)})
    return frame


@observe(name="clickhouse.insert", as_type="tool", capture_input=False, capture_output=False)
def insert_df(table: str, frame: pd.DataFrame) -> None:
    """Append a DataFrame to a table (columns must match the table's)."""
    client().insert_df(table, frame)
    get_client().update_current_span(input={"table": table, "columns": list(frame.columns)}, output={"rows": len(frame)})


def has_table(name: str) -> bool:
    """True when ClickHouse is configured and the table exists in the current database."""
    if not configured():
        return False
    result = client().query(
        "SELECT count() FROM system.tables WHERE database = currentDatabase() AND name = {name:String}",
        parameters={"name": name},
    )
    return result.result_rows[0][0] > 0


def run_sql_file(relative_path: str) -> None:
    """Run every statement of a file in sql_derek/ (statements end with ';', comments start with '--')."""
    text = (ROOT / relative_path).read_text()
    for statement in text.split(";"):
        lines = [line.split("--")[0] for line in statement.splitlines()]
        if "".join(lines).strip():
            client().command("\n".join(lines))
