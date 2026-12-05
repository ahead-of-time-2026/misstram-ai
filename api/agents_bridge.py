"""Calls into the agents package (imported lazily) with mock fallbacks."""
import json
from pathlib import Path

from common import config
from common.models import Proposal, RouteResponse, RunSummary, StationCrowd

MOCKS = Path(__file__).resolve().parent.parent / "web" / "mocks"


def load_mock(name: str):
    return json.loads((MOCKS / f"{name}.json").read_text())


def _real_agents():
    """Return the agents module when it can be used, else None."""
    if config.USE_STUBS:
        return None
    try:
        import agents
    except ImportError:
        return None
    ready = hasattr(agents, "run_traveler") and hasattr(agents, "run_operator")
    return agents if ready else None


def mock_crowd() -> list[StationCrowd]:
    return [StationCrowd(**station) for station in load_mock("crowd")]


def mock_proposals() -> list[Proposal]:
    return [Proposal(**proposal) for proposal in load_mock("proposals")]


def mock_run() -> RunSummary:
    return RunSummary(**load_mock("run"))


def route(request) -> RouteResponse:
    agents = _real_agents()
    if agents is None:
        return RouteResponse(**load_mock("route"))
    return RouteResponse.model_validate(agents.run_traveler(request))


def operator(trigger: dict) -> list[Proposal]:
    agents = _real_agents()
    if agents is None:
        return mock_proposals()
    return [Proposal.model_validate(p) for p in agents.run_operator(trigger)]
