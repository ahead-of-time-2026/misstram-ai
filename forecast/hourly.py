"""Hourly split of a forecast run (SQL view `hourly_forecast`, see sql/003_hourly.sql)."""
from pathlib import Path

from common import clickhouse
from forecast.service import QUANTILE_COLUMNS

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "003_hourly.sql"


def create_view() -> None:
    """Create or replace the `venue_event_uplift` and `hourly_forecast` views."""
    lines = [line for line in SQL_FILE.read_text().splitlines() if not line.lstrip().startswith("--")]
    for statement in "\n".join(lines).split(";"):
        if statement.strip():
            clickhouse.get_client().command(statement.strip())


def materialize_hourly(run_id: str) -> int:
    """Store the hourly quantiles of a run in `forecasts` (target_hour set). Returns rows now stored."""
    columns = ", ".join(QUANTILE_COLUMNS)
    client = clickhouse.get_client()
    client.command(
        "INSERT INTO forecasts (run_id, created_at, model_size, covariates_used, source, station_id, "
        f"target_day, target_hour, horizon, {columns}) "
        f"SELECT run_id, created_at, model_size, covariates_used, 'timestral', station_id, target_day, "
        f"hour, horizon, {columns} FROM hourly_forecast WHERE run_id = {{run_id:String}}",
        parameters={"run_id": run_id})
    result = client.query("SELECT count() FROM forecasts WHERE run_id = {r:String} AND isNotNull(target_hour)",
                          parameters={"r": run_id})
    return int(result.result_rows[0][0])


def hourly_crowd(run_id: str, day, hour: int) -> list[dict]:
    """Rows shaped like GET /api/stations/crowd for one hour of one run."""
    df = clickhouse.query_df(
        "SELECT h.station_id AS station_id, s.name AS name, s.lat AS lat, s.lon AS lon, "
        "h.ratio_q10 AS r10, h.ratio_q50 AS r50, h.ratio_q90 AS r90, h.q10 AS e10, h.q50 AS e50, h.q90 AS e90 "
        "FROM hourly_forecast AS h INNER JOIN stations AS s ON s.station_id = h.station_id "
        "WHERE h.run_id = {run_id:String} AND h.target_day = {day:Date} AND h.hour = {hour:UInt8}",
        {"run_id": run_id, "day": day, "hour": hour})
    return [{"station_id": str(r.station_id), "name": r.name, "lat": r.lat, "lon": r.lon,
             "ratio_to_normal": {"q10": r.r10, "q50": r.r50, "q90": r.r90},
             "entries_hour": {"q10": r.e10, "q50": r.e50, "q90": r.e90}} for r in df.itertuples()]
