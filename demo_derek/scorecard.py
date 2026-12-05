"""Scorecard: how good are the agent and its forecasts, measured in Langfuse and ClickHouse.

Langfuse scores (written on each agent trace):
- policy_check        1 if every proposal comes from the action catalogue (agent rule check)
- drafts_grounded     share of Mistral Large 4 drafts that passed the kind and number checks
- human_decision      the operator's verdict on a proposal: approved 1, edited 0.5, rejected 0
- replay_wape_* / replay_coverage_*   forecast vs what really happened (baseline, and with / without the signal)

ClickHouse gives the human side in detail: every decision per action kind, from `operator_decisions`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
from langfuse import get_client

from forecast_derek import db

SCORES = [
    ("policy_check", "Agent: proposals from the catalogue (0-1)"),
    ("drafts_grounded", "Agent: Mistral drafts that passed the checks (0-1)"),
    ("human_decision", "Operator verdict (approved 1, edited 0.5, rejected 0)"),
    ("replay_wape_baseline", "Model alone: WAPE % over the window"),
    ("replay_coverage_baseline", "Model alone: % of actuals inside q10-q90"),
    ("replay_wape_without_signal", "Event days, without the event: WAPE %"),
    ("replay_wape_with_signal", "Event days, with the event: WAPE %"),
    ("replay_coverage_without_signal", "Event days, without the event: % inside q10-q90"),
    ("replay_coverage_with_signal", "Event days, with the event: % inside q10-q90"),
]


def langfuse_scores(days: int = 7) -> pd.DataFrame:
    """Count and mean of each score over the last `days` days, read back from the Langfuse API."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = []
    for name, meaning in SCORES:
        response = get_client().api.scores.get_many(name=name, limit=100, from_timestamp=since)
        # Numeric scores only: other apps in the same project may use the same name for categorical scores.
        values = [float(s.value) for s in getattr(response, "data", [])
                  if getattr(s, "data_type", "NUMERIC") == "NUMERIC" and isinstance(s.value, (int, float))]
        rows.append({"score": name, "meaning": meaning, "count": len(values),
                     "mean": round(sum(values) / len(values), 2) if values else None})
    return pd.DataFrame(rows)


def human_decisions() -> pd.DataFrame:
    """Decisions per action kind, from ClickHouse `operator_decisions`."""
    if not db.has_table("operator_decisions"):
        return pd.DataFrame()
    return db.query_df(
        "SELECT JSONExtractString(edited_payload, 'kind') AS kind, "
        "countIf(decision = 'approved') AS approved, countIf(decision = 'edited') AS edited, "
        "countIf(decision = 'rejected') AS rejected, count() AS decisions, "
        "round(countIf(decision != 'rejected') / count(), 2) AS approval_rate "
        "FROM operator_decisions WHERE JSONExtractString(edited_payload, 'kind') != '' "
        "GROUP BY kind ORDER BY decisions DESC")


def agent_runs() -> pd.DataFrame:
    """Agent runs per signal and drafter, from ClickHouse `agent_outputs`."""
    if not db.has_table("agent_outputs"):
        return pd.DataFrame()
    return db.query_df(
        "SELECT JSONExtractString(payload, 'trigger') AS signal, "
        "if(JSONExtractString(payload, 'drafted_by') = 'rules', 'rules', 'Mistral Large 4') AS drafted_by, "
        "count() AS runs FROM agent_outputs WHERE agent = 'run_summary' "
        "GROUP BY signal, drafted_by ORDER BY runs DESC")
