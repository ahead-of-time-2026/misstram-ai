"""Pydantic models matching docs/contracts.md."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class Quantiles(BaseModel):
    q10: float
    q50: float
    q90: float


class StationCrowd(BaseModel):
    station_id: str
    name: str
    lat: float
    lon: float
    ratio_to_normal: Quantiles
    entries_hour: Quantiles
    drivers: list[str] = []


class Point(BaseModel):
    lat: float
    lon: float


class RouteRequest(BaseModel):
    from_: Point = Field(alias="from")
    to: Point
    depart_at: datetime

    model_config = {"populate_by_name": True}


class Leg(BaseModel):
    mode: str
    line: str
    from_: str = Field(alias="from")
    to: str
    crowd_ratio_q90: float

    model_config = {"populate_by_name": True}


class CrowdScore(BaseModel):
    q50: float
    q90: float


class Itinerary(BaseModel):
    rank: int
    summary: str
    arrival_scheduled: str
    crowd_score: CrowdScore
    legs: list[Leg]
    explanation: str


class RouteResponse(BaseModel):
    run_id: str
    itineraries: list[Itinerary]
    uncertain: bool = False
    question: str | None = None


class ProposalForecast(BaseModel):
    station: str
    ratio_q50: float
    ratio_q90: float


class ProposalOption(BaseModel):
    cover: Literal["q90", "q50"]
    action: str
    expected_entries: int


class Proposal(BaseModel):
    proposal_id: str
    run_id: str
    kind: Literal["broadcast", "extra_trains", "staff"]
    title: str
    details: str
    forecast: ProposalForecast
    options: list[ProposalOption]
    recommended: Literal["q90", "q50"]
    max_redirected: int
    risk: str
    status: Literal["pending", "approved", "edited", "rejected"] = "pending"


class DecisionRequest(BaseModel):
    decision: Literal["approved", "edited", "rejected"]
    edited_details: str | None = None


class Decision(BaseModel):
    status: Literal["approved", "edited", "rejected"]
    sandbox_message_id: str | None = None


class PlanStep(BaseModel):
    step: int
    agent: str
    goal: str


class RunStep(BaseModel):
    agent: str
    tool: str
    args: dict = {}
    sql: str | None = None
    timestral_call: str | None = None
    duration_ms: int


class RunSummary(BaseModel):
    run_id: str
    trigger: str
    plan: list[PlanStep]
    steps: list[RunStep]
    cost_usd: float
    latency_ms: int
    langfuse_trace_url: str


class Disruption(BaseModel):
    line: str
    from_station: str
    to_station: str
    source: Literal["prim", "injected"]
    start_ts: datetime | None = None
    end_ts: datetime | None = None
    severity: str | None = None


class ContextCovariates(BaseModel):
    day: date
    rain_mm: float
    temp_max: float
    bank_holiday: bool
    school_holiday: bool
    day_of_week: int
    events: list[dict] = []
