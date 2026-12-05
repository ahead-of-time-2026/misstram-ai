"""ClickHouse client factory and DataFrame helpers."""
from functools import lru_cache

import pandas as pd
import clickhouse_connect

from common import config


@lru_cache(maxsize=1)
def get_client():
    """Return a shared ClickHouse client built from the environment."""
    return clickhouse_connect.get_client(
        host=config.CLICKHOUSE_HOST,
        port=config.CLICKHOUSE_PORT,
        username=config.CLICKHOUSE_USER,
        password=config.CLICKHOUSE_PASSWORD,
        secure=True,
    )


def query_df(sql: str, parameters: dict | None = None) -> pd.DataFrame:
    """Run a SELECT and return the result as a DataFrame."""
    return get_client().query_df(sql, parameters=parameters)


def insert_df(table: str, df: pd.DataFrame) -> None:
    """Append a DataFrame to a table."""
    get_client().insert_df(table, df)
