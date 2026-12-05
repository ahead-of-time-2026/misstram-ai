"""Orchestrator: plans the run, decides what Timestral forecasts, delegates, and makes the final call.

Two entry points:
- run_traveler(RouteRequest) -> RouteResponse: three ranked itineraries with crowd ranges.
- run_operator(trigger) -> list[Proposal]: drafted actions, always `pending` (a human approves them).

Numbers shown to people come only from Timestral quantiles (via the forecasts table) and the journey planner.
"""
import contextvars
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from common import config, tracing
from common.models import (CrowdScore, Itinerary, Leg, PlanStep, Proposal, ProposalForecast, ProposalOption,
                           RouteRequest, RouteResponse)

from agents import llm, subagents, tools
from agents.handoffs import ContextReport, DisruptionReport, ForecastRequest, OperatorTrigger, Plan, StationForecast
from agents.recorder import RunRecorder

KNOWN_AGENTS = {"orchestrator", "context", "disruption", "itinerary", "forecast", "critic", "drafter"}
SMALL_MODEL_LIMIT = 10

DEFAULT_PLANS = {
    "traveler": [("itinerary", "Get three candidate journeys from the journey planner"),
                 ("context", "Events, weather and calendar around the departure time"),
                 ("disruption", "Check incidents on the lines of the candidates"),
                 ("forecast", "Forecast crowds at the leg and event stations with Timestral"),
                 ("critic", "Reject disrupted routes and ranges too wide to decide"),
                 ("drafter", "Explain each route in simple French")],
    "operator": [("context", "Events, weather and calendar for the time window"),
                 ("disruption", "Check incidents and redistribute the closed line's load"),
                 ("forecast", "Forecast crowds at event and disrupted stations with Timestral"),
                 ("critic", "Check ranges and the redirection cap"),
                 ("drafter", "Draft actions sized at q90 and at the median, pending approval")],
}


def _trace_url(obs) -> str:
    client = tracing.get_langfuse()
    if obs is None or client is None:
        return ""
    return client.get_trace_url(trace_id=obs.trace_id) or ""


def start_plan(pool: ThreadPoolExecutor, recorder: RunRecorder, side: str, request: dict):
    """Write the plan while the sources are read (latency): the plan call keeps the trace context of the run."""
    return pool.submit(contextvars.copy_context().run, make_plan, recorder, side, request)


def make_plan(recorder: RunRecorder, side: str, request: dict) -> list[PlanStep]:
    default = Plan(steps=[PlanStep(step=i + 1, agent=a, goal=g) for i, (a, g) in enumerate(DEFAULT_PLANS[side])])
    with tracing.span("orchestrator.plan", input=request, as_type="agent") as obs:
        plan = llm.ask_json(recorder, "orchestrator", config.MISTRAL_LARGE_MODEL, llm.prompt("orchestrator_plan"),
                            {"side": side, "request": request}, Plan, lambda: default)
        if not plan.steps or any(step.agent not in KNOWN_AGENTS for step in plan.steps):
            plan = default
        if obs is not None:
            obs.update(output=plan.model_dump(mode="json"))
    recorder.plan = plan.steps
    recorder.output("orchestrator.plan", plan)
    return plan.steps


def decide_forecast(recorder: RunRecorder, at: datetime, candidate_ids: list[str], context: ContextReport,
                    disruption: DisruptionReport, area_ids: list[str] | None = None) -> ForecastRequest:
    """Mistral Large chooses stations, horizon, model size and covariates through a tool call.

    `area_ids` are the stations around a disrupted segment: the redistribution needs them in the same run.
    """
    area_ids = area_ids or []
    allowed = list(dict.fromkeys(candidate_ids + context.event_station_ids + area_ids))

    def offline_args() -> dict:
        return {"station_ids": allowed, "start": at.date().isoformat(), "horizon_days": 1,
                "with_events": bool(context.event_station_ids),
                "model": "mistralai/Timestral-209M" if len(allowed) <= SMALL_MODEL_LIMIT else "mistralai/Timestral-28M",
                "reason": "Leg and event stations for the target day"}

    facts = {"target_time": at, "candidate_station_ids": candidate_ids,
             "event_station_ids": context.event_station_ids, "disruption_area_station_ids": area_ids, "drivers": context.drivers + disruption.drivers,
             "covariates": context.covariates.model_dump(mode="json")}
    with tracing.span("orchestrator.decide_forecast", input=facts, as_type="agent") as obs:
        calls = llm.call_tool(recorder, "orchestrator", config.MISTRAL_LARGE_MODEL,
                              llm.prompt("orchestrator_forecast"), facts, tools.FORECAST_TOOL, offline_args)
        request = ForecastRequest.model_validate(calls[0] if calls else offline_args())
        # Guardrail: only known stations; every leg station must be forecast or the route cannot be scored,
        # and every station around a disrupted segment must be forecast or the load cannot be moved.
        chosen = [sid for sid in request.station_ids if sid in allowed]
        missing = [sid for sid in dict.fromkeys(candidate_ids + area_ids) if sid not in chosen]
        request.station_ids = chosen + missing
        # The hourly split (sql/003_hourly.sql) reads the with-event forecast; without an event the covariate is 0.
        request.with_events = True
        if obs is not None:
            obs.update(output={**request.model_dump(mode="json"), "added_by_guardrail": missing})
    recorder.output("orchestrator.forecast_request", request)
    return request


def _apply_stub_redistribution(crowd: dict[str, StationForecast], adjustments: list[dict]) -> None:
    """Stub redistribution returns ratio deltas; the real one (LOT 06) writes `source=disruption` rows instead."""
    for item in adjustments:
        station = crowd.get(str(item.get("station_id")))
        if station is not None and "extra_ratio_q90" in item:
            station.ratio_q90 += float(item["extra_ratio_q90"])
            station.source = "disruption"


def _relevant(disruption: DisruptionReport) -> list:
    """Active disruptions on the lines the disruption agent flagged (live PRIM lists every line of the network).

    Guardrail: a flagged line is always redistributed, even when the agent did not ask for it.
    """
    flagged = {subagents.normalize_line(line) for line in disruption.affected_lines}
    if flagged:
        disruption.redistribute = True
    return [item for item in disruption.active if subagents.normalize_line(item.line) in flagged]


def _forecast_and_redistribute(recorder, at, candidate_ids, context, disruption, area_ids=None):
    if area_ids is None:
        relevant = _relevant(disruption)
        area_ids = tools.disruption_area(recorder, relevant)[0] if relevant else []
    request = decide_forecast(recorder, at, candidate_ids, context, disruption, area_ids)
    forecast_run_id = tools.run_forecast(recorder, request)
    adjustments = []
    for item in _relevant(disruption):
        try:
            adjustments += tools.redistribute(recorder, item, at, forecast_run_id)
        except Exception as error:  # e.g. a live message naming a station we cannot place
            recorder.output("tool.redistribution_error", {"disruption": item.model_dump(mode="json"),
                                                          "error": str(error)[:300]})
    crowd = tools.crowd_numbers(recorder, forecast_run_id, request.station_ids, at,
                                context.covariates.school_holiday)
    _apply_stub_redistribution(crowd, adjustments)
    return crowd, adjustments


def run_traveler(request: RouteRequest) -> RouteResponse:
    if isinstance(request, dict):
        request = RouteRequest.model_validate(request)
    at = request.depart_at.replace(tzinfo=None)
    payload = request.model_dump(mode="json", by_alias=True)
    recorder = RunRecorder(trigger=f"Route request at {at:%Y-%m-%d %H:%M}")
    with tracing.span("traveler_run", input=payload, as_type="agent") as root, ThreadPoolExecutor(1) as pool:
        recorder.trace_url = _trace_url(root)
        plan = start_plan(pool, recorder, "traveler", payload)

        candidates = tools.candidate_itineraries(recorder, request.from_, request.to, at)
        raw = tools.gather_context(recorder, at.date())
        context = subagents.context_agent(recorder, at, raw)
        run_lines = sorted({leg["line"] for c in candidates for leg in c["legs"]})
        disruption = subagents.disruption_agent(recorder, tools.list_disruptions(recorder, at), run_lines)
        relevant = _relevant(disruption)
        area_ids, closed_ids = tools.disruption_area(recorder, relevant) if relevant else ([], [])
        if closed_ids:  # ask the planner for journeys that avoid the closed stations
            known = {c["summary"] for c in candidates}
            for extra in tools.itineraries_avoiding(recorder, request.from_, request.to, at, closed_ids):
                if extra["summary"] not in known:
                    candidates.append(extra)
                    known.add(extra["summary"])
        candidates = [c for c in candidates if all(leg["from_station_id"] and leg["to_station_id"]
                                                   for leg in c["legs"])]

        leg_ids = list(dict.fromkeys(sid for c in candidates for leg in c["legs"]
                                     for sid in (leg["from_station_id"], leg["to_station_id"])))
        plan.result()
        crowd, _ = _forecast_and_redistribute(recorder, at, leg_ids, context, disruption, area_ids)

        scored = _score_candidates(candidates, crowd,
                                   {subagents.normalize_line(line) for line in disruption.affected_lines})
        verdict = subagents.critic_agent(
            recorder, {"side": "traveler", "disrupted_lines": disruption.affected_lines,
                       "max_relative_width": subagents.MAX_RELATIVE_WIDTH, "candidates": scored},
            forced_rejections=[c["index"] for c in scored if c["uses_disrupted_line"]])

        draft = subagents.traveler_drafter(
            recorder, [{**c, "drivers": context.drivers + disruption.drivers} for c in scored])
        response = _final_traveler_call(recorder, scored, verdict, draft)
        if root is not None:
            root.update(output=response.model_dump(mode="json", by_alias=True),
                        metadata={"run_id": recorder.run_id})
    recorder.finish()
    tracing.flush()
    return response


def _score_candidates(candidates: list[dict], crowd: dict[str, StationForecast], disrupted: set[str]) -> list[dict]:
    """Crowd per leg = worst of its two stations; crowd score = worst leg. Candidates without numbers are dropped."""
    scored = []
    for index, candidate in enumerate(candidates):
        legs, q10s, q50s, q90s = [], [], [], []
        for leg in candidate["legs"]:
            stations = [crowd.get(leg["from_station_id"]), crowd.get(leg["to_station_id"])]
            stations = [s for s in stations if s is not None]
            if not stations:
                break
            worst = max(stations, key=lambda s: s.ratio_q90)
            legs.append({"mode": leg["mode"], "line": leg["line"], "from": leg["from"], "to": leg["to"],
                         "crowd_ratio_q90": round(worst.ratio_q90, 2)})
            q10s.append(worst.ratio_q10), q50s.append(worst.ratio_q50), q90s.append(worst.ratio_q90)
        else:
            scored.append({
                "index": index, "summary": candidate["summary"], "arrival_scheduled": candidate["arrival_scheduled"],
                "legs": legs, "crowd_q10": round(max(q10s), 2), "crowd_q50": round(max(q50s), 2),
                "crowd_q90": round(max(q90s), 2),
                "relative_width": round(subagents.relative_width(max(q10s), max(q50s), max(q90s)), 2),
                "uses_disrupted_line": any(subagents.normalize_line(leg["line"]) in disrupted
                                           for leg in candidate["legs"])})
    return scored


def _final_traveler_call(recorder, scored, verdict, draft) -> RouteResponse:
    """Orchestrator's final call: usable routes first, then scheduled arrival, then crowd q90."""
    with recorder.step("orchestrator", "final_call", {"rejected": verdict.rejected_itineraries}):
        texts = {t.index: t.explanation for t in draft.texts}
        ordered = sorted(scored, key=lambda c: (c["index"] in verdict.rejected_itineraries,
                                                c["arrival_scheduled"], c["crowd_q90"]))
        itineraries = [Itinerary(
            rank=rank, summary=c["summary"], arrival_scheduled=c["arrival_scheduled"],
            crowd_score=CrowdScore(q50=c["crowd_q50"], q90=c["crowd_q90"]),
            legs=[Leg.model_validate(leg) for leg in c["legs"]],
            explanation=texts.get(c["index"], c["summary"])) for rank, c in enumerate(ordered, start=1)]
        uncertain = verdict.uncertain or not itineraries
        question = verdict.question if itineraries else "Nous n'avons pas encore de prévision pour ce trajet. Réessayer plus tard ?"
        response = RouteResponse(run_id=recorder.run_id, itineraries=itineraries, uncertain=uncertain,
                                 question=question if uncertain else None)
    recorder.output("orchestrator.final", response)
    return response


def _parse_trigger(trigger) -> OperatorTrigger:
    if isinstance(trigger, OperatorTrigger):
        return trigger
    if isinstance(trigger, str):
        start = datetime.fromisoformat(trigger)
        return OperatorTrigger(start=start, end=start.replace(hour=min(start.hour + 2, 23)))
    return OperatorTrigger.model_validate({k: v for k, v in dict(trigger).items() if v is not None})


def run_operator(trigger) -> list[Proposal]:
    trigger = _parse_trigger(trigger)
    at = trigger.start.replace(tzinfo=None)
    window = f"{trigger.start:%H:%M}-{trigger.end:%H:%M}"
    payload = trigger.model_dump(mode="json")
    recorder = RunRecorder(trigger=f"{trigger.reason} ({trigger.start:%Y-%m-%d} {window})")
    with tracing.span("operator_run", input=payload, as_type="agent") as root, ThreadPoolExecutor(1) as pool:
        recorder.trace_url = _trace_url(root)
        plan = start_plan(pool, recorder, "operator", payload)

        raw = tools.gather_context(recorder, at.date())
        context = subagents.context_agent(recorder, at, raw)
        active = tools.list_disruptions(recorder, at)
        injected = [item for item in active if item.source == "injected"]
        disruption = subagents.disruption_agent(recorder, injected or active, [])
        plan.result()
        crowd, adjustments = _forecast_and_redistribute(recorder, at, [], context, disruption)

        redirected = _redirected_per_station(adjustments, crowd)
        watched = _stations_to_act_on(crowd, redirected, context.event_station_ids)
        facts = [subagents.operator_facts(crowd[sid], _normal_hour(crowd[sid]), redirected.get(sid, 0), window,
                                          disruption.affected_lines,
                                          _alternative_lines(sid, adjustments, crowd, disruption.affected_lines))
                 for sid in watched]
        verdict = subagents.critic_agent(recorder, {"side": "operator", "stations": facts,
                                                    "disrupted_lines": disruption.affected_lines}, [])
        if facts:
            draft = subagents.operator_drafter(recorder, facts, context.drivers + disruption.drivers)
            proposals = _final_operator_call(recorder, draft, facts, verdict)
        else:
            proposals = []
        if not proposals:
            proposals = [_monitoring_proposal(recorder, crowd, window)]
        if root is not None:
            root.update(output=[p.model_dump(mode="json") for p in proposals], metadata={"run_id": recorder.run_id})
    recorder.finish()
    tracing.flush()
    return proposals


ACTION_RATIO_Q90 = 1.2  # q90 above 1.2x normal: worth an operator's look
MAX_PROPOSALS = 4


def _stations_to_act_on(crowd: dict[str, StationForecast], redirected: dict[str, int],
                        event_ids: list[str]) -> list[str]:
    """Stations that receive redirected load, host an event or are forecast well above normal (busiest first)."""
    keep = [sid for sid, s in crowd.items()
            if redirected.get(sid, 0) > 0 or s.ratio_q90 >= ACTION_RATIO_Q90 or (sid in event_ids and s.ratio_q90 > 1)]
    keep.sort(key=lambda sid: (redirected.get(sid, 0), crowd[sid].ratio_q90), reverse=True)
    return keep[:MAX_PROPOSALS]


def _alternative_lines(station_id: str, adjustments: list[dict], crowd: dict[str, StationForecast],
                       disrupted) -> list[str]:
    """Open lines for one station: its own lines, plus the lines of the stations that take its load when closed."""
    closed = {subagents.normalize_line(line) for line in disrupted}
    related = {station_id} | {str(item["station_id"]) for item in adjustments
                              if station_id in item.get("from_stations", [])}
    lines = set()
    for sid in related:
        station = crowd.get(sid)
        for label in (station.lines if station else []):
            if subagents.normalize_line(label) not in closed:
                lines.add(subagents.normalize_line(label).upper())
    return sorted(lines)


def _normal_hour(station: StationForecast) -> float:
    if station.normal_hour:
        return station.normal_hour
    return station.entries_hour_q50 / station.ratio_q50 if station.ratio_q50 else 0.0


def _monitoring_proposal(recorder: RunRecorder, crowd: dict[str, StationForecast], window: str) -> Proposal:
    """Explicit "no action needed" answer: one `staff` proposal to keep watching the busiest forecast station.

    The operator view always shows something to approve or reject, and the numbers are still Timestral's.
    """
    busiest = max(crowd.values(), key=lambda s: s.ratio_q90, default=None)
    station = busiest.name if busiest else "Network"
    proposal = Proposal(
        proposal_id=str(uuid.uuid4()), run_id=recorder.run_id, kind="staff",
        title="No action needed: keep monitoring",
        details=f"No station needs extra trains or messages for {window}. Busiest forecast: {station}.",
        forecast=ProposalForecast(station=station, ratio_q50=round(busiest.ratio_q50, 2) if busiest else 0.0,
                                  ratio_q90=round(busiest.ratio_q90, 2) if busiest else 0.0),
        options=[ProposalOption(cover="q90", action=f"Usual staff, watch {station}",
                                expected_entries=round(busiest.entries_hour_q90) if busiest else 0),
                 ProposalOption(cover="q50", action="No change",
                                expected_entries=round(busiest.entries_hour_q50) if busiest else 0)],
        recommended="q50", max_redirected=0, risk="Forecast within the usual range.", status="pending")
    recorder.output("orchestrator.final", [proposal.model_dump(mode="json")])
    return proposal


def _redirected_per_station(adjustments: list[dict], crowd: dict[str, StationForecast]) -> dict[str, int]:
    """Redirected travelers per station from the redistribution (Timestral volume moved, nothing new)."""
    result: dict[str, int] = {}
    for item in adjustments:
        sid = str(item.get("station_id"))
        if "redirected_travelers" in item:
            result[sid] = result.get(sid, 0) + int(item["redirected_travelers"])
        elif "extra_ratio_q90" in item and sid in crowd:
            result[sid] = result.get(sid, 0) + round(float(item["extra_ratio_q90"]) * _normal_hour(crowd[sid]))
    return result


def _final_operator_call(recorder, draft, facts, verdict) -> list[Proposal]:
    by_station = {item["station_id"]: item for item in facts}
    with recorder.step("orchestrator", "final_call", {"proposals": len(draft.proposals)}):
        proposals = []
        for text in draft.proposals:
            fact = by_station[text.station_id]
            risk = text.risk + (" Forecast range is wide: check before approving." if verdict.uncertain else "")
            proposals.append(Proposal(
                proposal_id=str(uuid.uuid4()), run_id=recorder.run_id, kind=text.kind, title=text.title,
                details=text.details,
                forecast=ProposalForecast(station=fact["station"], ratio_q50=fact["ratio_q50"],
                                          ratio_q90=fact["ratio_q90"]),
                options=[ProposalOption(cover="q90", action=text.action_q90, expected_entries=fact["entries_hour_q90"]),
                         ProposalOption(cover="q50", action=text.action_q50, expected_entries=fact["entries_hour_q50"])],
                recommended=text.recommended, max_redirected=fact["redirected_travelers_cap"], risk=risk,
                status="pending"))
    recorder.output("orchestrator.final", [p.model_dump(mode="json") for p in proposals])
    return proposals
