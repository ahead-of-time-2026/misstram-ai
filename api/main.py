"""FastAPI app: traveler, operator and supervision endpoints. See docs/contracts.md."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from api import agents_bridge, store
from common import config
from common.models import (
    Decision, DecisionRequest, Disruption, Proposal, RouteRequest, RouteResponse,
    RunSummary, StationCrowd,
)

PARIS = ZoneInfo("Europe/Paris")

# Proposals seen by this process (from the operator agent or the stubs).
PROPOSALS: dict[str, Proposal] = {}


def _safe(fn, *args, default=None):
    """Run a ClickHouse call; the demo keeps working if the database is unreachable."""
    try:
        return fn(*args)
    except Exception as error:  # noqa: BLE001
        print(f"[api] {fn.__name__} failed: {error}")
        return default


@asynccontextmanager
async def lifespan(app: FastAPI):
    _safe(store.ensure_tables)
    yield


app = FastAPI(title="MissTram API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


def _remember(proposals: list[Proposal]) -> None:
    for proposal in proposals:
        PROPOSALS[proposal.proposal_id] = proposal
        _safe(store.save_agent_output, proposal.run_id, "operator_proposal", proposal.model_dump())


def _restore_proposals() -> None:
    """Add proposals stored in ClickHouse (also by other processes, e.g. `make demo`), or the mocks in stub mode."""
    for payload in _safe(store.load_agent_outputs, "operator_proposal", default=[]):
        if payload.get("proposal_id") in PROPOSALS:
            continue
        try:
            proposal = Proposal.model_validate(payload)
        except ValueError:  # written before a contract change
            continue
        PROPOSALS[proposal.proposal_id] = proposal
    if not PROPOSALS and config.USE_STUBS:
        for proposal in agents_bridge.mock_proposals():
            PROPOSALS[proposal.proposal_id] = proposal


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "stubs": config.USE_STUBS}


@app.get("/api/stations/crowd", response_model=list[StationCrowd])
def stations_crowd(at: datetime | None = None):
    """Crowd forecast per station for one hour: Timestral hourly quantiles of the widest run of that day."""
    if config.USE_STUBS:
        return agents_bridge.mock_crowd()
    at = at or datetime.now(PARIS)
    if at.tzinfo is not None:
        at = at.astimezone(PARIS).replace(tzinfo=None)
    return _safe(store.load_crowd, at, default=[])


@app.post("/api/route", response_model=RouteResponse)
def route(request: RouteRequest):
    return agents_bridge.route(request)


@app.get("/api/operator/proposals", response_model=list[Proposal])
def list_proposals():
    _restore_proposals()
    decisions = _safe(store.load_decisions, default={})
    result = []
    for proposal in PROPOSALS.values():
        status = decisions.get(proposal.proposal_id)
        if status:
            proposal = proposal.model_copy(update={"status": status})
        result.append(proposal)
    return result


@app.post("/api/operator/proposals/{proposal_id}/decision", response_model=Decision)
def decide(proposal_id: str, body: DecisionRequest):
    _restore_proposals()
    proposal = PROPOSALS.get(proposal_id)
    if proposal is None:
        raise HTTPException(404, "Unknown proposal")
    _safe(store.save_decision, proposal.run_id, proposal_id, body.decision, body.edited_details or "")
    message_id = None
    if body.decision in ("approved", "edited"):
        message_id = _safe(
            store.save_sandbox_message, proposal.run_id, proposal_id, proposal.kind,
            {"title": proposal.title, "details": body.edited_details or proposal.details,
             "forecast": proposal.forecast.model_dump(), "decision": body.decision},
        )
    PROPOSALS[proposal_id] = proposal.model_copy(update={"status": body.decision})
    return Decision(status=body.decision, sandbox_message_id=message_id)


class IncidentRequest(BaseModel):
    line: str = "9"
    from_station: str = "Michel-Ange - Molitor"
    to_station: str = "Porte de Saint-Cloud"


@app.post("/api/demo/incident", response_model=Disruption)
def demo_incident(body: IncidentRequest = IncidentRequest()):
    """Inject a disruption (source=injected) for the demo."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    _safe(store.save_disruption, body.line, body.from_station, body.to_station, now)
    return Disruption(line=body.line, from_station=body.from_station,
                      to_station=body.to_station, source="injected", start_ts=now)


class TriggerRequest(BaseModel):
    start: datetime
    end: datetime
    reason: str = "Operator request"


@app.post("/api/operator/trigger", response_model=list[Proposal])
def operator_trigger(body: TriggerRequest):
    """Run the operator agent on a time window and return its new proposals."""
    proposals = agents_bridge.operator(
        {"start": body.start.isoformat(), "end": body.end.isoformat(), "reason": body.reason}
    )
    _remember(proposals)
    return proposals


@app.get("/api/backtest")
def backtest():
    """Latest stored backtest (the README numbers), read from ClickHouse."""
    return _safe(store.load_backtest, default={})


@app.get("/api/runs/{run_id}", response_model=RunSummary)
def get_run(run_id: str):
    stored = _safe(store.load_agent_outputs, "run_summary", run_id, default=[])
    if stored:
        payload = stored[0]
        if "cost_eur" in payload:  # runs stored before the USD rename (prices were already USD)
            payload["cost_usd"] = payload.pop("cost_eur")
        return RunSummary.model_validate(payload)
    if config.USE_STUBS:
        return agents_bridge.mock_run().model_copy(update={"run_id": run_id})
    raise HTTPException(404, "Unknown run")
