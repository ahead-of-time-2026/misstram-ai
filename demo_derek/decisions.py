"""The human side: the operator approves, edits or rejects a proposal.

- every decision lands in ClickHouse `operator_decisions`
- approved and edited actions land in `sandbox_messages` (status 'sandbox_only'): nothing reaches the real world
- the decision is also a Langfuse score on the agent's trace (approved 1, edited 0.5, rejected 0), so the
  approval rate becomes an evaluation of the agent
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pandas as pd
from langfuse import get_client

from forecast_derek import db

SCORE = {"approved": 1.0, "edited": 0.5, "rejected": 0.0}


def decide(run: dict, proposal: dict, decision: str, edited_details: str = "", option: dict | None = None,
           operator: str = "operator") -> dict:
    if decision not in SCORE:
        raise ValueError(f"decision must be one of {sorted(SCORE)}")
    db.run_sql_file("sql_derek/control_room.sql")
    now = datetime.now(timezone.utc)
    details = edited_details if decision == "edited" and edited_details else proposal["details"]
    payload = {"operator": operator, "kind": proposal["kind"], "title": proposal["title"], "details": details,
               "stations": proposal["stations"], "day": proposal["day"], "option": option}
    db.insert_df("operator_decisions", pd.DataFrame([{
        "run_id": run["run_id"], "proposal_id": proposal["proposal_id"], "decision": decision,
        "edited_payload": json.dumps(payload, ensure_ascii=False), "decided_at": now,
    }]))
    message_id = None
    if decision in ("approved", "edited"):
        message_id = str(uuid.uuid4())
        db.insert_df("sandbox_messages", pd.DataFrame([{
            "message_id": message_id, "run_id": run["run_id"], "proposal_id": proposal["proposal_id"],
            "kind": proposal["kind"], "payload": json.dumps(payload, ensure_ascii=False),
            "status": "sandbox_only", "created_at": now,
        }]))
    score_error = None
    if run.get("trace_id"):
        try:
            langfuse = get_client()
            langfuse.create_score(name="human_decision", value=SCORE[decision], trace_id=run["trace_id"],
                                  data_type="NUMERIC", comment=f"{decision}: {proposal['title']}")
            langfuse.flush()
        except Exception as error:  # a missing score must not lose the decision
            score_error = f"{type(error).__name__}: {error}"
    return {"status": decision, "sandbox_message_id": message_id, "decided_at": now.isoformat(),
            "details": details, "score_error": score_error}


def outbox(run_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(decisions, sandbox messages) recorded for one agent run, read back from ClickHouse."""
    decisions = db.query_df(
        "SELECT decided_at, decision, JSONExtractString(edited_payload, 'title') AS title, "
        "JSONExtractString(edited_payload, 'operator') AS operator, proposal_id "
        "FROM operator_decisions WHERE run_id = {run_id:String} ORDER BY decided_at",
        parameters={"run_id": run_id})
    messages = db.query_df(
        "SELECT created_at, kind, status, JSONExtractString(payload, 'title') AS title, "
        "JSONExtractString(payload, 'details') AS details, message_id "
        "FROM sandbox_messages WHERE run_id = {run_id:String} ORDER BY created_at",
        parameters={"run_id": run_id})
    return decisions, messages
