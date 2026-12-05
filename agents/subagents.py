"""Sub-agents: context, disruption, critic, drafter.

Each one is a single Mistral call with a typed output, wrapped in an agent span. Its output is checked against
its input (no invented station, line or number) and stored in `agent_outputs`. The `offline_*` answers are the
deterministic replies used only when LLM_OFFLINE=true.
"""
import json
import math
import re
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


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", ".")) for n in _NUMBER.findall(text)}


def only_known_numbers(text: str, facts) -> bool:
    """True when every number in `text` appears in `facts` (also rounded to 1 decimal). Guards rule 1."""
    known = _numbers(json.dumps(facts, default=str, ensure_ascii=False))
    known |= {round(n, 1) for n in known}
    return all(any(abs(n - k) < 0.011 for k in known) for n in _numbers(text))


def _template_explanation(item: dict) -> str:
    text = (f"{item['summary']} : arrivée prévue à {item['arrival_scheduled']}, jusqu'à "
            + f"{item['crowd_q90']:.1f}".replace(".", ",") + " fois plus de monde que d'habitude.")
    if item.get("uses_disrupted_line"):
        text += " Une ligne de ce trajet est perturbée."
    return text


def traveler_drafter(recorder: RunRecorder, facts: list[dict]) -> TravelerDraft:
    def offline_answer() -> TravelerDraft:
        return TravelerDraft(texts=[ItineraryText(index=i["index"], explanation=_template_explanation(i))
                                    for i in facts])

    by_index = {item["index"]: item for item in facts}
    with tracing.span("drafter_agent", input=facts, as_type="agent") as obs:
        draft = llm.ask_json(recorder, "drafter", config.MISTRAL_SMALL_MODEL, llm.prompt("drafter_traveler"),
                             {"itineraries": facts}, TravelerDraft, offline_answer)
        draft.texts = [text for text in draft.texts if text.index in by_index]
        replaced = []
        for text in draft.texts:
            if not only_known_numbers(text.explanation, by_index[text.index]):
                replaced.append(text.index)
                text.explanation = _template_explanation(by_index[text.index])
        if replaced:
            recorder.output("drafter.number_check", {"replaced_by_template": replaced})
        if obs is not None:
            obs.update(output=draft.model_dump(mode="json"))
    recorder.output("drafter", draft)
    return draft


_LINE_MENTION = re.compile(r"(?i)(?<![\w-])(?:lines?|lignes?|metro|métro|rer|m)[\s-]*([0-9]{1,2}\s?(?:bis)?|[a-e])\b")
_LINE_PREFIX = re.compile(r"(?i)^(?:lines?|lignes?|metro|métro|rer|m)[\s-]*")


def normalize_line(line) -> str:
    """Canonical line key: 'METRO 9', 'M9', 'ligne 9' -> '9'; 'RER B', 'RER-B' -> 'b'; '7 bis' -> '7bis'."""
    text = str(line).strip()
    return _LINE_PREFIX.sub("", text).replace(" ", "").lower() if _LINE_PREFIX.match(text + " ") else \
        text.replace(" ", "").lower()


def mentioned_lines(text: str) -> set[str]:
    """Line names a free text refers to ("line 9", "ligne 7 bis", "M9", "métro 9", "RER B", "RER-B")."""
    return {match.replace(" ", "").lower() for match in _LINE_MENTION.findall(text)}


def relies_on_disrupted_line(text: str, disrupted_lines) -> bool:
    return bool(mentioned_lines(text) & {normalize_line(line) for line in disrupted_lines})


def operator_facts(station, normal_hour: float, redirected: int, window: str,
                   disrupted_lines=(), alternative_lines=()) -> dict:
    """Numbers the operator drafter may use: all derived from Timestral quantiles."""
    extra_q90 = max(0.0, station.entries_hour_q90 - normal_hour)
    extra_q50 = max(0.0, station.entries_hour_q50 - normal_hour)
    return {
        "station_id": station.station_id, "station": station.name, "window": window,
        "ratio_q50": round(station.ratio_q50, 2), "ratio_q90": round(station.ratio_q90, 2),
        "entries_hour_q50": round(station.entries_hour_q50), "entries_hour_q90": round(station.entries_hour_q90),
        "extra_trains_q90": math.ceil(extra_q90 / TRAIN_CAPACITY), "extra_trains_q50": math.ceil(extra_q50 / TRAIN_CAPACITY),
        "redirected_travelers_cap": redirected,
        "disrupted_lines": sorted(set(map(str, disrupted_lines))),
        "alternative_lines": sorted(set(map(str, alternative_lines)) - set(map(str, disrupted_lines))),
    }


def operator_drafter(recorder: RunRecorder, facts: list[dict], drivers: list[str]) -> OperatorDraft:
    def offline_answer() -> OperatorDraft:
        return OperatorDraft(proposals=[_template_proposal(item, drivers) for item in facts])

    known = {item["station_id"]: item for item in facts}
    with tracing.span("drafter_agent", input={"facts": facts, "drivers": drivers}, as_type="agent") as obs:
        draft = llm.ask_json(recorder, "drafter", config.MISTRAL_SMALL_MODEL, llm.prompt("drafter_operator"),
                             {"stations": facts, "drivers": drivers}, OperatorDraft, offline_answer)
        draft.proposals = [p for p in draft.proposals if p.station_id in known]
        replaced = []
        for i, proposal in enumerate(draft.proposals):
            item = known[proposal.station_id]
            text = " ".join([proposal.title, proposal.details, proposal.action_q90, proposal.action_q50, proposal.risk])
            if not only_known_numbers(text, {"facts": item, "drivers": drivers}):
                replaced.append(proposal.station_id)
                draft.proposals[i] = _template_proposal(item, drivers)
        if replaced:
            recorder.output("drafter.number_check", {"replaced_by_template": replaced})
        rewritten = enforce_no_disrupted_line(draft, known, drivers)
        if rewritten:
            recorder.output("drafter.disrupted_line_check", {"rewritten_without_disrupted_line": rewritten})
        if obs is not None:
            obs.update(output=draft.model_dump(mode="json"))
    recorder.output("drafter", draft)
    return draft


def enforce_no_disrupted_line(draft: OperatorDraft, facts_by_station: dict, drivers: list[str]) -> list[str]:
    """Rewrite any proposal that relies on a disrupted line (e.g. extra trains on it) from the facts.

    The template sends extra trains to the alternative lines that receive the redistributed load. Returns the
    station ids that were rewritten.
    """
    rewritten = []
    for i, proposal in enumerate(draft.proposals):
        item = facts_by_station[proposal.station_id]
        text = " ".join([proposal.title, proposal.details, proposal.action_q90, proposal.action_q50])
        if relies_on_disrupted_line(text, item.get("disrupted_lines", [])):
            draft.proposals[i] = _template_proposal(item, drivers)
            rewritten.append(proposal.station_id)
    return rewritten


def _template_proposal(item: dict, drivers: list[str]) -> ProposalText:
    """Deterministic proposal built only from the facts (offline mode, or when the draft invents a number)."""
    kind = "extra_trains" if item["extra_trains_q90"] > 0 else "broadcast"
    if kind == "extra_trains":
        alternatives = item.get("alternative_lines") or []
        on_lines = f" on line {', '.join(alternatives)}" if alternatives else ""
        action_q90 = f"{item['extra_trains_q90']} extra train(s){on_lines} at {item['station']}, {item['window']}"
        action_q50 = f"{item['extra_trains_q50']} extra train(s){on_lines} at {item['station']}, {item['window']}"
    else:
        action_q90 = f"Screens and app message at {item['station']}, {item['window']}"
        action_q50 = f"App message only for {item['station']}, {item['window']}"
    return ProposalText(
        kind=kind, station_id=item["station_id"], title=f"Crowd peak expected at {item['station']}",
        details=f"{item['station']}, {item['window']}. " + "; ".join(drivers),
        action_q90=action_q90, action_q50=action_q50,
        recommended="q90" if item["ratio_q90"] >= 1.5 else "q50",
        risk=f"Up to {item['ratio_q90']}x normal entries (q90) at {item['station']}")
