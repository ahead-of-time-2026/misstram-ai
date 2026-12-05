"""Sub-agents: context, disruption, critic, drafter.

Each one is a single Mistral call with a typed output, wrapped in an agent span. Its output is checked against
its input (no invented station, line or number) and stored in `agent_outputs`. The `offline_*` answers are the
deterministic replies used only when LLM_OFFLINE=true.
"""
import math
from datetime import datetime

from common import config, tracing
from common.models import Disruption

from agents import llm
from agents.handoffs import (ContextReport, CriticVerdict, DisruptionReport, ItineraryText, OperatorDraft,
                             ProposalText, TravelerDraft)
from agents.recorder import RunRecorder
from agents.tools import build_covariates

# Approximate passengers per metro train (5-car MF67/MF01 at normal load). To verify per line with RATP figures.
TRAIN_CAPACITY = 600
# Relative width (q90 - q10) / q50 above which the critic calls a forecast uncertain.
MAX_RELATIVE_WIDTH = 0.8


def context_agent(recorder: RunRecorder, at: datetime, raw: dict) -> ContextReport:
    covariates = build_covariates(at.date(), raw)
    known_ids = {sid for event in raw["events"] for sid in event.get("station_ids", [])}

    def offline_answer() -> ContextReport:
        drivers = [f"{e.get('title', 'Event')} at {e['venue']}, ends {str(e.get('end_ts', ''))[11:16]}"
                   for e in raw["events"]]
        if covariates.rain_mm > 0:
            drivers.append(f"Rain {covariates.rain_mm:g} mm")
        return ContextReport(covariates=covariates, event_station_ids=sorted(known_ids), drivers=drivers)

    with tracing.span("context_agent", input={"at": at, "raw": raw}, as_type="agent") as obs:
        report = llm.ask_json(recorder, "context", config.MISTRAL_SMALL_MODEL, llm.prompt("context"),
                              {"target_time": at, "covariates": covariates.model_dump(mode="json"), **raw},
                              ContextReport, offline_answer)
        report.covariates = covariates  # covariates always come from the sources, never from the model
        report.event_station_ids = [sid for sid in report.event_station_ids if sid in known_ids]
        if obs is not None:
            obs.update(output=report.model_dump(mode="json"))
    recorder.output("context", report)
    return report


def disruption_agent(recorder: RunRecorder, active: list[Disruption], run_lines: list[str]) -> DisruptionReport:
    known_lines = {item.line for item in active}

    def offline_answer() -> DisruptionReport:
        return DisruptionReport(
            active=active, affected_lines=sorted(known_lines), redistribute=bool(active),
            drivers=[f"Line {d.line} disrupted between {d.from_station} and {d.to_station} ({d.source})"
                     for d in active])

    with tracing.span("disruption_agent", input={"active": [d.model_dump(mode="json") for d in active],
                                                 "run_lines": run_lines}, as_type="agent") as obs:
        if not active:
            report = DisruptionReport()
        else:
            report = llm.ask_json(recorder, "disruption", config.MISTRAL_SMALL_MODEL, llm.prompt("disruption"),
                                  {"active": [d.model_dump(mode="json") for d in active], "run_lines": run_lines},
                                  DisruptionReport, offline_answer)
            report.active = [d for d in report.active if d.line in known_lines] or active
            report.affected_lines = [line for line in report.affected_lines if line in known_lines]
        if obs is not None:
            obs.update(output=report.model_dump(mode="json"))
    recorder.output("disruption", report)
    return report


def relative_width(q10: float, q50: float, q90: float) -> float:
    return (q90 - q10) / q50 if q50 else math.inf


def critic_agent(recorder: RunRecorder, facts: dict, forced_rejections: list[int]) -> CriticVerdict:
    """Large model check. Hard rules (disrupted lines) are enforced in code on top of the model's verdict."""

    def offline_answer() -> CriticVerdict:
        widths = [c["relative_width"] for c in facts.get("candidates", []) if c["index"] not in forced_rejections]
        uncertain = bool(widths) and min(widths) > MAX_RELATIVE_WIDTH
        return CriticVerdict(
            uncertain=uncertain,
            question="Vous préférez arriver plus tôt ou voyager moins serré ?" if uncertain else None,
            rejected_itineraries=forced_rejections,
            notes=[f"Candidate {i} uses a disrupted line" for i in forced_rejections])

    with tracing.span("critic_agent", input=facts, as_type="agent") as obs:
        verdict = llm.ask_json(recorder, "critic", config.MISTRAL_LARGE_MODEL, llm.prompt("critic"), facts,
                               CriticVerdict, offline_answer)
        verdict.rejected_itineraries = sorted(set(verdict.rejected_itineraries) | set(forced_rejections))
        if verdict.uncertain and not verdict.question:
            verdict.question = "Vous préférez arriver plus tôt ou voyager moins serré ?"
        if obs is not None:
            obs.update(output=verdict.model_dump(mode="json"))
    recorder.output("critic", verdict)
    return verdict


def traveler_drafter(recorder: RunRecorder, facts: list[dict]) -> TravelerDraft:
    def offline_answer() -> TravelerDraft:
        texts = []
        for item in facts:
            text = (f"{item['summary']} : arrivée prévue à {item['arrival_scheduled']}, jusqu'à "
                    f"{item['crowd_q90']:.1f}".replace(".", ",") + " fois plus de monde que d'habitude.")
            if item.get("uses_disrupted_line"):
                text += " Une ligne de ce trajet est perturbée."
            texts.append(ItineraryText(index=item["index"], explanation=text))
        return TravelerDraft(texts=texts)

    with tracing.span("drafter_agent", input=facts, as_type="agent") as obs:
        draft = llm.ask_json(recorder, "drafter", config.MISTRAL_SMALL_MODEL, llm.prompt("drafter_traveler"),
                             {"itineraries": facts}, TravelerDraft, offline_answer)
        if obs is not None:
            obs.update(output=draft.model_dump(mode="json"))
    recorder.output("drafter", draft)
    return draft


def operator_facts(station, normal_hour: float, redirected: int, window: str) -> dict:
    """Numbers the operator drafter may use: all derived from Timestral quantiles."""
    extra_q90 = max(0.0, station.entries_hour_q90 - normal_hour)
    extra_q50 = max(0.0, station.entries_hour_q50 - normal_hour)
    return {
        "station_id": station.station_id, "station": station.name, "window": window,
        "ratio_q50": round(station.ratio_q50, 2), "ratio_q90": round(station.ratio_q90, 2),
        "entries_hour_q50": round(station.entries_hour_q50), "entries_hour_q90": round(station.entries_hour_q90),
        "extra_trains_q90": math.ceil(extra_q90 / TRAIN_CAPACITY), "extra_trains_q50": math.ceil(extra_q50 / TRAIN_CAPACITY),
        "redirected_travelers_cap": redirected,
    }


def operator_drafter(recorder: RunRecorder, facts: list[dict], drivers: list[str]) -> OperatorDraft:
    def offline_answer() -> OperatorDraft:
        proposals = []
        for item in facts:
            kind = "extra_trains" if item["extra_trains_q90"] > 0 else "broadcast"
            if kind == "extra_trains":
                action_q90 = f"{item['extra_trains_q90']} extra train(s) at {item['station']}, {item['window']}"
                action_q50 = f"{item['extra_trains_q50']} extra train(s) at {item['station']}, {item['window']}"
            else:
                action_q90 = f"Screens and app message at {item['station']}, {item['window']}"
                action_q50 = f"App message only for {item['station']}, {item['window']}"
            proposals.append(ProposalText(
                kind=kind, station_id=item["station_id"], title=f"Crowd peak expected at {item['station']}",
                details=f"{item['station']}, {item['window']}. " + "; ".join(drivers),
                action_q90=action_q90, action_q50=action_q50,
                recommended="q90" if item["ratio_q90"] >= 1.5 else "q50",
                risk=f"Up to {item['ratio_q90']}x normal entries (q90) at {item['station']}"))
        return OperatorDraft(proposals=proposals)

    known_ids = {item["station_id"] for item in facts}
    with tracing.span("drafter_agent", input={"facts": facts, "drivers": drivers}, as_type="agent") as obs:
        draft = llm.ask_json(recorder, "drafter", config.MISTRAL_SMALL_MODEL, llm.prompt("drafter_operator"),
                             {"stations": facts, "drivers": drivers}, OperatorDraft, offline_answer)
        draft.proposals = [p for p in draft.proposals if p.station_id in known_ids]
        if obs is not None:
            obs.update(output=draft.model_dump(mode="json"))
    recorder.output("drafter", draft)
    return draft
