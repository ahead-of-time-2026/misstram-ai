"""Run recorder: plan, steps, SQL and Timestral calls, cost, and storage in ClickHouse.

One recorder per run. It keeps the run summary in memory (for GET /api/runs/{id}) and writes every
agent and tool output to the `agent_outputs` table.
"""
import json
import logging
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from common import tracing
from common.clickhouse import get_client, query_df
from common.models import PlanStep, RunStep, RunSummary

log = logging.getLogger(__name__)

_RUNS: dict[str, RunSummary] = {}


def get_run_summary(run_id: str) -> RunSummary | None:
    """Return the summary of a run made by this process, or read it from ClickHouse."""
    if run_id in _RUNS:
        return _RUNS[run_id]
    try:
        df = query_df(
            "SELECT payload FROM agent_outputs WHERE run_id = {run_id:String} AND agent = 'run_summary' "
            "ORDER BY ts DESC LIMIT 1",
            {"run_id": run_id},
        )
    except Exception as error:  # table not created yet
        log.warning("Cannot read run summary: %s", error)
        return None
    if df.empty:
        return None
    return RunSummary.model_validate_json(df.iloc[0]["payload"])


class RunRecorder:
    def __init__(self, trigger: str):
        self.run_id = str(uuid.uuid4())
        self.trigger = trigger
        self.plan: list[PlanStep] = []
        self.steps: list[RunStep] = []
        self.cost_eur = 0.0
        self.trace_url = ""
        self._started = time.perf_counter()
        self._outputs: list[tuple[str, datetime, str]] = []

    def add_cost(self, cost_eur: float) -> None:
        self.cost_eur += cost_eur

    def output(self, agent: str, payload) -> None:
        """Keep an agent or tool output for the `agent_outputs` table."""
        if hasattr(payload, "model_dump"):
            payload = payload.model_dump(mode="json", by_alias=True)
        text = json.dumps(payload, default=str, ensure_ascii=False)
        self._outputs.append((agent, datetime.now(timezone.utc), text))

    @contextmanager
    def step(self, agent: str, tool: str, args: dict | None = None):
        """Time a tool or agent step, trace it as a span and add it to the run summary."""
        args = args or {}
        record = RunStep(agent=agent, tool=tool, args=_jsonable(args), duration_ms=0)
        started = time.perf_counter()
        with tracing.span(f"{agent}.{tool}", input=record.args, as_type="tool") as obs:
            try:
                yield record
            finally:
                record.duration_ms = int((time.perf_counter() - started) * 1000)
                self.steps.append(record)
                if obs is not None:
                    obs.update(metadata={"sql": record.sql, "timestral_call": record.timestral_call,
                                         "duration_ms": record.duration_ms})

    def run_sql(self, record: RunStep, sql: str, parameters: dict | None = None):
        """Run a SELECT, keep its exact text on the step, and trace it as its own span."""
        record.sql = sql if record.sql is None else f"{record.sql};\n{sql}"
        with tracing.span("clickhouse.query", input={"sql": sql, "parameters": _jsonable(parameters or {})}) as obs:
            df = query_df(sql, parameters)
            if obs is not None:
                obs.update(output={"rows": len(df)})
            return df

    def finish(self) -> RunSummary:
        summary = RunSummary(
            run_id=self.run_id, trigger=self.trigger, plan=self.plan, steps=self.steps,
            cost_eur=round(self.cost_eur, 6), latency_ms=int((time.perf_counter() - self._started) * 1000),
            langfuse_trace_url=self.trace_url,
        )
        _RUNS[self.run_id] = summary
        self.output("run_summary", summary)
        self._store()
        return summary

    def _store(self) -> None:
        rows = [[self.run_id, agent, ts, payload] for agent, ts, payload in self._outputs]
        try:
            get_client().insert("agent_outputs", rows, column_names=["run_id", "agent", "ts", "payload"])
        except Exception as error:  # the schema is owned by LOT 01; never break a run on storage
            log.warning("agent_outputs not written (%d rows): %s", len(rows), error)


def _jsonable(value):
    return json.loads(json.dumps(value, default=str))
