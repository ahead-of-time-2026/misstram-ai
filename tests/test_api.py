"""FastAPI smoke tests in stub mode: no ClickHouse, no agents, no network."""
import pytest
from fastapi.testclient import TestClient

from api import main
from common import config


class FakeStore:
    """In-memory replacement for api.store (which needs ClickHouse)."""

    def __init__(self):
        self.decisions = {}
        self.messages = []
        self.disruptions = []
        self.outputs = []

    def ensure_tables(self):
        pass

    def save_decision(self, run_id, proposal_id, decision, edited):
        self.decisions[proposal_id] = decision

    def load_decisions(self):
        return dict(self.decisions)

    def save_sandbox_message(self, run_id, proposal_id, kind, payload):
        self.messages.append((proposal_id, kind, payload))
        return f"msg-{len(self.messages)}"

    def save_disruption(self, *args):
        self.disruptions.append(args)

    def save_agent_output(self, run_id, agent, payload):
        self.outputs.append((run_id, agent))

    def load_agent_outputs(self, agent, run_id=None):
        return []


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(config, "USE_STUBS", True)
    fake = FakeStore()
    for name in dir(fake):
        if not name.startswith("_") and callable(getattr(fake, name)):
            monkeypatch.setattr(main.store, name, getattr(fake, name))
    main.PROPOSALS.clear()
    with TestClient(main.app) as c:
        c.fake = fake
        yield c
    main.PROPOSALS.clear()


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True, "stubs": True}


def test_stations_crowd_matches_contract(client):
    r = client.get("/api/stations/crowd")
    assert r.status_code == 200
    stations = r.json()
    assert stations
    first = stations[0]
    for key in ("station_id", "name", "lat", "lon", "ratio_to_normal", "entries_hour"):
        assert key in first
    assert set(first["ratio_to_normal"]) >= {"q10", "q50", "q90"}


def test_route_returns_itineraries(client):
    body = {"from": {"lat": 48.85, "lon": 2.35}, "to": {"lat": 48.86, "lon": 2.36},
            "depart_at": "2026-12-12T18:00:00"}
    r = client.post("/api/route", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["itineraries"]


def test_proposals_list_and_decision_flow(client):
    proposals = client.get("/api/operator/proposals").json()
    assert proposals and all(p["status"] == "pending" for p in proposals)
    pid = proposals[0]["proposal_id"]

    r = client.post(f"/api/operator/proposals/{pid}/decision", json={"decision": "approved"})
    assert r.status_code == 200
    assert r.json()["status"] == "approved" and r.json()["sandbox_message_id"] == "msg-1"
    assert client.fake.messages[0][2]["decision"] == "approved"
    after = {p["proposal_id"]: p["status"] for p in client.get("/api/operator/proposals").json()}
    assert after[pid] == "approved"

    # a rejection stores the decision but sends nothing to the sandbox
    other = proposals[1]["proposal_id"] if len(proposals) > 1 else pid
    r = client.post(f"/api/operator/proposals/{other}/decision", json={"decision": "rejected"})
    assert r.json() == {"status": "rejected", "sandbox_message_id": None}
    assert len(client.fake.messages) == 1


def test_decision_unknown_proposal_is_404(client):
    r = client.post("/api/operator/proposals/nope/decision", json={"decision": "approved"})
    assert r.status_code == 404


def test_decision_validation_error(client):
    pid = client.get("/api/operator/proposals").json()[0]["proposal_id"]
    assert client.post(f"/api/operator/proposals/{pid}/decision", json={"decision": "maybe"}).status_code == 422


def test_demo_incident(client):
    r = client.post("/api/demo/incident", json={"line": "9", "from_station": "A", "to_station": "B"})
    assert r.status_code == 200
    assert r.json()["source"] == "injected" and r.json()["line"] == "9"
    assert client.fake.disruptions[0][:3] == ("9", "A", "B")
    assert client.post("/api/demo/incident").json()["line"] == "9"  # defaults


def test_operator_trigger(client):
    r = client.post("/api/operator/trigger", json={"start": "2026-12-12T17:00:00", "end": "2026-12-12T23:00:00"})
    assert r.status_code == 200 and r.json()
    assert {o[1] for o in client.fake.outputs} == {"operator_proposal"}


def test_run_summary_stub(client):
    r = client.get("/api/runs/abc")
    assert r.status_code == 200 and r.json()["run_id"] == "abc"


def test_run_unknown_without_stubs(client, monkeypatch):
    monkeypatch.setattr(config, "USE_STUBS", False)
    assert client.get("/api/runs/abc").status_code == 404


def test_survives_unreachable_database(monkeypatch):
    """_safe: ClickHouse failures never break the demo endpoints."""
    monkeypatch.setattr(config, "USE_STUBS", True)

    def boom(*a, **k):
        raise ConnectionError("down")

    for name in ("ensure_tables", "load_decisions", "load_agent_outputs", "save_decision",
                 "save_sandbox_message", "save_agent_output"):
        monkeypatch.setattr(main.store, name, boom)
    main.PROPOSALS.clear()
    with TestClient(main.app) as c:
        proposals = c.get("/api/operator/proposals").json()
        assert proposals
        r = c.post(f"/api/operator/proposals/{proposals[0]['proposal_id']}/decision", json={"decision": "approved"})
        assert r.status_code == 200 and r.json()["sandbox_message_id"] is None
    main.PROPOSALS.clear()
