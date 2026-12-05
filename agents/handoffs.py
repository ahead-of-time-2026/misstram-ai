"""Typed handoffs between agents. Every agent returns one of these models, never free text."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from common.models import ContextCovariates, Disruption, PlanStep

AgentName = Literal["orchestrator", "context", "disruption", "itinerary", "forecast", "critic", "drafter"]


class Plan(BaseModel):
    """Orchestrator output: the steps it intends to run and which agent owns each one."""
    steps: list[PlanStep]
    reasoning: str = ""


class OperatorTrigger(BaseModel):
    """What starts an operator run: a time window, and why (API: {"start", "end", "reason"})."""
    start: datetime
    end: datetime
    reason: str = "Scheduled check"


class ContextReport(BaseModel):
    """Context agent output: covariates for Timestral and drivers a human can read."""
    covariates: ContextCovariates
    event_station_ids: list[str] = []
    drivers: list[str] = []


class DisruptionReport(BaseModel):
    """Disruption agent output: which disruptions matter for this run."""
    active: list[Disruption] = []
    affected_lines: list[str] = []
    redistribute: bool = False
    drivers: list[str] = []


class ForecastRequest(BaseModel):
    """Arguments of the forecast_station_days tool, chosen by the orchestrator."""
    station_ids: list[str]
    start: date
    horizon_days: int = 1
    with_events: bool = True
    model: str = "mistralai/Timestral-28M"
    reason: str = ""


class StationForecast(BaseModel):
    """Crowd numbers for one station, all taken from Timestral quantiles."""
    station_id: str
    name: str = ""
    ratio_q10: float
    ratio_q50: float
    ratio_q90: float
    entries_hour_q10: float
    entries_hour_q50: float
    entries_hour_q90: float
    normal_hour: float = 0.0
    lines: list[str] = []
    source: Literal["timestral", "disruption", "stub"] = "timestral"


class CriticVerdict(BaseModel):
    """Critic output: is the answer safe to give, and what to ask if not."""
    uncertain: bool = False
    question: str | None = None
    rejected_itineraries: list[int] = Field(default_factory=list, description="0-based candidate indexes")
    notes: list[str] = []


class ItineraryText(BaseModel):
    index: int
    explanation: str


class TravelerDraft(BaseModel):
    """Drafter output for the traveler: one short French explanation per itinerary."""
    texts: list[ItineraryText]


class ProposalText(BaseModel):
    kind: Literal["broadcast", "extra_trains", "staff"]
    station_id: str
    title: str
    details: str
    action_q90: str
    action_q50: str
    recommended: Literal["q90", "q50"] = "q90"
    risk: str


class OperatorDraft(BaseModel):
    """Drafter output for the operator: proposals picked from the fixed action catalogue."""
    proposals: list[ProposalText]
