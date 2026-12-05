"""ClickHouse reads and writes used by the API. Everything goes through common.clickhouse."""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from common.clickhouse import get_client

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "010_api_tables.sql"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ensure_tables() -> None:
    """Create the API tables if they are missing (idempotent)."""
    client = get_client()
    lines = [line for line in SQL_FILE.read_text().splitlines() if not line.strip().startswith("--")]
    for statement in "\n".join(lines).split(";"):
        if statement.strip():
            client.command(statement.strip())


def _insert(table: str, columns: list[str], row: list) -> None:
    get_client().insert(table, [row], column_names=columns)


def save_decision(run_id: str, proposal_id: str, decision: str, edited_payload: str) -> None:
    _insert(
        "operator_decisions",
        ["run_id", "proposal_id", "decision", "edited_payload", "decided_at"],
        [run_id, proposal_id, decision, edited_payload, _now()],
    )


def save_sandbox_message(run_id: str, proposal_id: str, kind: str, payload: dict) -> str:
    """Store the message that would be sent. Nothing is ever sent."""
    message_id = str(uuid.uuid4())
    _insert(
        "sandbox_messages",
        ["message_id", "run_id", "proposal_id", "kind", "payload", "status", "created_at"],
        [message_id, run_id, proposal_id, kind, json.dumps(payload, ensure_ascii=False),
         "sandbox_only", _now()],
    )
    return message_id


def save_disruption(line: str, from_station: str, to_station: str, ts: datetime) -> None:
    """Store an injected incident. `ts` is sent timezone-aware (UTC) so ClickHouse never reads it as local time."""
    ts = ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    _insert(
        "disruptions",
        ["ts", "line", "from_station", "to_station", "source"],
        [ts, line, from_station, to_station, "injected"],
    )


def save_agent_output(run_id: str, agent: str, payload: dict) -> None:
    _insert(
        "agent_outputs",
        ["run_id", "agent", "ts", "payload"],
        [run_id, agent, _now(), json.dumps(payload, ensure_ascii=False, default=str)],
    )


def load_agent_outputs(agent: str, run_id: str | None = None) -> list[dict]:
    """Return the payloads of an agent, newest first."""
    sql = "SELECT payload FROM agent_outputs WHERE agent = %(agent)s"
    params: dict = {"agent": agent}
    if run_id:
        sql += " AND run_id = %(run_id)s"
        params["run_id"] = run_id
    sql += " ORDER BY ts DESC LIMIT 200"
    rows = get_client().query(sql, parameters=params).result_rows
    return [json.loads(row[0]) for row in rows]


def load_decisions() -> dict[str, str]:
    """Latest decision per proposal: proposal_id -> decision."""
    rows = get_client().query(
        "SELECT proposal_id, argMax(decision, decided_at) "
        "FROM operator_decisions GROUP BY proposal_id"
    ).result_rows
    return {row[0]: row[1] for row in rows}


def load_crowd(at: datetime) -> list[dict]:
    """Hourly crowd per station at `at` (Paris time) from the run of that day covering the most stations."""
    from forecast.hourly import hourly_crowd

    rows = get_client().query(
        "SELECT run_id FROM forecasts WHERE target_day = {d:Date} AND source = 'timestral' "
        "AND isNotNull(target_hour) GROUP BY run_id ORDER BY uniqExact(station_id) DESC, max(created_at) DESC "
        "LIMIT 1", parameters={"d": at.date()}).result_rows
    if not rows:
        return []
    return hourly_crowd(rows[0][0], at.date(), at.hour)


def load_backtest() -> dict:
    """Headline of the latest backtest run (all station-days): Timestral with every covariate vs seasonal naive."""
    rows = get_client().query(
        "SELECT variant, n, mae, wape, cov80, model_size, start_day, end_day FROM backtest_metrics "
        "WHERE run_id = (SELECT argMax(run_id, created_at) FROM backtest_metrics WHERE model_size = '209M') "
        "AND subset = 'all' AND variant IN ('timestral_full', 'seasonal_naive')").named_results()
    by = {r["variant"]: r for r in rows}
    full, naive = by["timestral_full"], by["seasonal_naive"]
    return {"model": f"Timestral-{full['model_size']}", "start": str(full["start_day"]), "end": str(full["end_day"]),
            "n": full["n"], "wape": full["wape"], "naive_wape": naive["wape"], "coverage_q10_q90": full["cov80"]}
