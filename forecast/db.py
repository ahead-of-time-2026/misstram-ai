"""ClickHouse access for the forecast, backtest and evals folders."""

from __future__ import annotations

from functools import lru_cache

from .config import ROOT, env


def configured() -> bool:
    """True when .env (or the shell) points at a ClickHouse service."""
    return bool(env("CLICKHOUSE_HOST"))


@lru_cache(maxsize=1)
def client():
    """clickhouse-connect client for the team's ClickHouse service (query_df, insert_df, command)."""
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
    """Run every statement of a file in sql/ (statements end with ';')."""
    text = (ROOT / relative_path).read_text()
    for statement in text.split(";"):
        lines = [line for line in statement.splitlines() if not line.strip().startswith("--")]
        if "".join(lines).strip():
            client().command("\n".join(lines))
