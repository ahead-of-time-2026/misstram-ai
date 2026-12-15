"""ClickHouse client factory and DataFrame helpers."""
import threading

import pandas as pd
import clickhouse_connect

from common import config


_local = threading.local()


def get_client():
    """Return this thread's ClickHouse client, built from the environment.

    A client holds one session, which cannot run concurrent queries, so threads never share one.
    """
    if not hasattr(_local, "client"):
        _local.client = clickhouse_connect.get_client(
            host=config.CLICKHOUSE_HOST,
            port=config.CLICKHOUSE_PORT,
            username=config.CLICKHOUSE_USER,
            password=config.CLICKHOUSE_PASSWORD,
            secure=True,
        )
    return _local.client


def query_df(sql: str, parameters: dict | None = None) -> pd.DataFrame:
    """Run a SELECT and return the result as a DataFrame."""
    return get_client().query_df(sql, parameters=parameters)


def insert_df(table: str, df: pd.DataFrame) -> None:
    """Append a DataFrame to a table."""
    get_client().insert_df(table, df)
