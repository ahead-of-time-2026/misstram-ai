"""The agent run: one signal in, forecast-backed proposals out, nothing sent.

1. plan      which stations, which days, which covariates, which Timestral model
2. data      daily entries (ClickHouse or IDFM open data), weather (Open-Meteo), past event days (from the data)
3. forecast  Timestral twice: baseline (without the signal) and scenario (with it). An accident has no history,
             so its scenario is a rule on top of the baseline: volume moves, no number is invented
4. impact    each station on the signal day(s) against a normal day -> crowd level (roles.SEVERITY_LEVELS)
5. draft     Mistral Large 4 picks actions from the catalogue and writes them; code checks kinds and numbers
6. store     forecasts + agent outputs in ClickHouse, one Langfuse trace; the operator decides afterwards
"""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from langfuse import get_client, observe

from forecast_derek import db
from forecast_derek.config import TIMESTRAL_MODEL, env
from forecast_derek.data import load_daily
from forecast_derek.run import FORECAST_COLUMNS, forecast_frame, store_forecasts
from forecast_derek.stations import STATION_NAMES

from . import roles
from .signals import Signal, detected_event_days, weather_daily

HORIZON_DAYS = 7
DAYS_BEFORE = 3  # the forecast starts 3 days before the signal day
QUANTILES = [c for c in FORECAST_COLUMNS if re.fullmatch(r"q\d\d", c)]
MISTRAL_MODEL = env("MISTRAL_MODEL", "mistral-large-4-0")

DRAFT_PROMPT = """You are the MissTram operations agent for Paris metro and RER stations.
The facts hold Timestral forecasts for one signal (event, weather change or accident), compared with a normal day.
Propose actions for a human operator, who will approve, edit or reject each one. Rules:
- Use only kinds listed in allowed_kinds of every station you name. Skip stations at level "normal".
- If no station is above "normal", return exactly one proposal of kind "monitor".
- At most one proposal per kind and station, at most 6 proposals, most urgent first.
- Every number you write must appear in the facts. Never invent times, capacities, counts or percentages.
- Plain English. title <= 12 words, details <= 30 words, why <= 30 words.
Answer with one JSON object:
{"summary": "<= 2 sentences for the operator",
 "proposals": [{"kind": "...", "station_ids": ["..."], "title": "...", "details": "...", "why": "..."}]}"""


@observe(name="agent.run", as_type="agent", capture_input=False, capture_output=False)
def run_agent(signal: Signal, model: str = TIMESTRAL_MODEL, use_mistral: bool = True, store: bool = True) -> dict:
    langfuse = get_client()
    run_id = str(uuid.uuid4())
    trace_id = langfuse.get_current_trace_id()
    steps: list[dict] = []

    def step(actor: str, what: str, detail: str = "", started: float | None = None) -> None:
        seconds = None if started is None else round(time.perf_counter() - started, 1)
        steps.append({"#": len(steps) + 1, "actor": actor, "what": what, "detail": detail, "seconds": seconds})

    # 1. Plan: the agent decides what to forecast.
    stations = signal.station_ids
    start = signal.day - timedelta(days=DAYS_BEFORE)
    end = start + timedelta(days=HORIZON_DAYS - 1)
    signal_days = [signal.day + timedelta(days=i) for i in range(signal.params.get("days", 1))]
    plan = {
        "stations": {s: STATION_NAMES[s] for s in stations},
        "days": f"{start} → {end}",
        "signal_days": [str(d) for d in signal_days],
        "model": model,
        "covariates": ["day_of_week", "bank_holiday", "event_flag", "rain_mm", "temp_max"],
        "scenario": signal.enters_as,
    }
    step("Agent", "Plans what to forecast",
         f"{', '.join(STATION_NAMES[s] for s in stations)} · {start} → {end} · {model.split('/')[-1]}")

    # 2. Data.
    started = time.perf_counter()
    history = load_daily(stations)
    observed_until = history.dropna(how="all").index.max().date()
    step("ClickHouse / IDFM", "Reads daily entries",
         f"{int(history.notna().sum().sum()):,} station-days, observed until {observed_until}", started)

    days = pd.date_range(history.index.min(), pd.Timestamp(end), freq="D")
    started = time.perf_counter()
    weather = weather_daily(days.min().date(), days.max().date()).reindex(days).ffill().bfill()
    past_events = detected_event_days(history, stations).reindex(days, fill_value=False) & (days < pd.Timestamp(start))
    step("Agent", "Builds the covariates",
         f"Weather from Open-Meteo; {int(past_events.sum())} past event days detected at these stations", started)

    def per_station(series: pd.Series) -> pd.DataFrame:
        return pd.DataFrame({s: series.astype(float) for s in stations}, index=days)

    baseline_known = {
        "event_flag": per_station(past_events),
        "rain_mm": per_station(weather["rain_mm"]),
        "temp_max": per_station(weather["temp_max"]),
    }

    # 3. Forecast: baseline, then the scenario.
    started = time.perf_counter()
    baseline = forecast_frame(stations, start, HORIZON_DAYS, with_events=False, model=model, history=history,
                              extra_known=baseline_known)
    step("Timestral", "Forecasts the baseline (without the signal)", f"{len(baseline)} station-days, q01 … q99", started)

    started = time.perf_counter()
    if signal.kind == "accident":
        scenario = redistribute(baseline, signal)
        closed = signal.params["closed_station"]
        step("Agent", "Applies the accident rule",
             f"{signal.params['share']:.0%} of {STATION_NAMES[closed]}'s forecast moves to "
             f"{', '.join(STATION_NAMES[s] for s in stations if s != closed)}, pro rata of their normal day", started)
    else:
        scenario_known = {name: frame.copy() for name, frame in baseline_known.items()}
        if signal.kind == "event":
            for day in signal_days:
                scenario_known["event_flag"].loc[pd.Timestamp(day)] = 1.0
        if signal.kind == "weather":
            scenario_known["rain_mm"].loc[pd.Timestamp(signal.day)] = signal.params["rain_mm"]
            scenario_known["temp_max"].loc[pd.Timestamp(signal.day)] = signal.params["temp_max"]
        scenario = forecast_frame(stations, start, HORIZON_DAYS, with_events=False, model=model, history=history,
                                  extra_known=scenario_known)
        step("Timestral", "Forecasts the scenario (with the signal)", signal.enters_as, started)

    # 4. Impact on the signal day(s), and accuracy against what really happened when the day is in the data.
    impact = impact_table(baseline, scenario, signal, signal_days, history)
    accuracy = replay_accuracy(baseline, scenario, signal, signal_days, history)
    if accuracy["days_scored"]:
        gaps = accuracy["data_gaps"]
        step("Agent", "Checks the forecast against what really happened",
             f"Baseline WAPE {accuracy['baseline']['wape_pct']}% on {accuracy['days_scored']} station-days"
             + (f"; with the signal on the signal days: {accuracy['signal_days_with']['wape_pct']}% vs "
                f"{accuracy['signal_days_without']['wape_pct']}% without" if accuracy.get("signal_days_with") else "")
             + (f"; {len(gaps)} data gap(s) left out for the operator to label" if gaps else ""))
    worst = impact.sort_values("ratio_risk", ascending=False).iloc[0]
    step("Agent", "Rates the crowd against a normal day",
         f"Worst: {worst['station']} on {worst['day']}, {worst['risk_q']} = {worst['ratio_risk']:.1f}× normal "
         f"({roles.SEVERITY_ICON[worst['level']]} {worst['level']})")

    # 5. Draft actions.
    started = time.perf_counter()
    facts = draft_facts(signal, impact)
    drafted_by, summary, note, accepted_share = "rules", "", "", 1.0
    proposals = rule_drafts(signal, impact)
    if use_mistral:
        try:
            answer = mistral_draft(facts)
            checked, rejected = check_drafts(answer.get("proposals", []), signal, impact, facts)
            accepted_share = len(checked) / max(1, len(checked) + rejected)
            if checked:
                proposals, drafted_by, summary = checked, f"Mistral Large 4 ({MISTRAL_MODEL})", answer.get("summary", "")
                note = f"{rejected} draft(s) failed the checks and were dropped" if rejected else "all drafts passed the checks"
            else:
                note = "no Mistral draft passed the checks: rule drafts used"
        except Exception as error:  # the demo must go on without the API
            note = f"Mistral unavailable ({type(error).__name__}): rule drafts used"
    for proposal in proposals:
        proposal.update(proposal_id=str(uuid.uuid4()), run_id=run_id, status="pending")
    step("Mistral Large 4" if drafted_by != "rules" else "Agent (rules)", "Drafts actions for the operator",
         f"{len(proposals)} proposal(s); {note or 'rules only'}", started)

    run = {
        "run_id": run_id, "trace_id": trace_id, "signal": signal.as_dict(), "plan": plan, "steps": steps,
        "history": history, "baseline": baseline, "scenario": scenario, "impact": impact,
        "proposals": proposals, "drafted_by": drafted_by, "accuracy": accuracy,
        "summary": summary or default_summary(signal, impact), "stored": False, "store_error": None,
        "trace_url": langfuse.get_trace_url(trace_id=trace_id) if trace_id else None,
    }

    # 6. Store.
    if store:
        started = time.perf_counter()
        try:
            store_run(run, signal)
            run["stored"] = True
            step("ClickHouse", "Stores forecasts and agent outputs", "forecasts, agent_outputs", started)
        except Exception as error:
            run["store_error"] = f"{type(error).__name__}: {error}"
            step("ClickHouse", "Could not store", run["store_error"], started)

    policy_ok = all(p["kind"] in roles.ACTIONS for p in proposals)
    langfuse.score_current_trace(name="policy_check", value=1.0 if policy_ok else 0.0,
                                 comment="every proposal uses a kind from the action catalogue")
    if drafted_by != "rules":
        langfuse.score_current_trace(name="drafts_grounded", value=accepted_share,
                                     comment="share of Mistral drafts that passed the kind and number checks")
    for name, block in (("baseline", "baseline"), ("with_signal", "signal_days_with"),
                        ("without_signal", "signal_days_without")):
        if accuracy.get(block):
            langfuse.score_current_trace(name=f"replay_wape_{name}", value=accuracy[block]["wape_pct"],
                                         comment=f"WAPE % vs what really happened, {accuracy[block]['n']} station-days")
            langfuse.score_current_trace(name=f"replay_coverage_{name}", value=accuracy[block]["coverage_pct"],
                                         comment="% of actuals inside the q10-q90 band")
    langfuse.update_current_span(
        input=signal.as_dict(),
        output={"run_id": run_id, "drafted_by": drafted_by, "proposals": [p["title"] for p in proposals],
                "worst": {"station": worst["station"], "ratio_risk": round(float(worst["ratio_risk"]), 2),
                          "level": worst["level"]}},
    )
    langfuse.flush()
    return run


def redistribute(baseline: pd.DataFrame, signal: Signal) -> pd.DataFrame:
    """Move `share` of the closed station's forecast on the signal day to the nearby stations, pro rata of their
    normal day. Only Timestral volume moves; nothing is added."""
    share, closed = signal.params["share"], signal.params["closed_station"]
    frame = baseline.copy()
    on_day = frame["target_day"] == signal.day
    closed_row = on_day & (frame["station_id"] == closed)
    moved = frame.loc[closed_row, QUANTILES].iloc[0] * share
    receivers = frame.loc[on_day & (frame["station_id"] != closed)]
    weights = receivers["normal_entries"] / receivers["normal_entries"].sum()
    frame.loc[closed_row, QUANTILES] = frame.loc[closed_row, QUANTILES] * (1 - share)
    for index, weight in weights.items():
        frame.loc[index, QUANTILES] = frame.loc[index, QUANTILES] + moved * weight
    return frame


def impact_table(baseline: pd.DataFrame, scenario: pd.DataFrame, signal: Signal, signal_days: list,
                 history: pd.DataFrame) -> pd.DataFrame:
    risk_q = "q95" if signal.kind == "accident" else "q90"  # an accident widens the band (docs/architecture.md)
    rows = []
    for day in signal_days:
        for station_id in signal.station_ids:
            base = baseline[(baseline["station_id"] == station_id) & (baseline["target_day"] == day)].iloc[0]
            scen = scenario[(scenario["station_id"] == station_id) & (scenario["target_day"] == day)].iloc[0]
            normal = float(base["normal_entries"])
            actual = history[station_id].get(pd.Timestamp(day), np.nan)
            ratio_risk = float(scen[risk_q]) / normal
            effect = float(scen["q50"]) / float(base["q50"]) - 1  # what the signal itself changes
            rows.append({
                "station_id": station_id, "station": STATION_NAMES[station_id], "day": str(day),
                "normal": round(normal), "baseline_q50": round(float(base["q50"])),
                "baseline_risk": round(float(base[risk_q])), "q50": round(float(scen["q50"])),
                "risk_entries": round(float(scen[risk_q])), "risk_q": risk_q,
                "ratio_q50": round(float(scen["q50"]) / normal, 2), "ratio_risk": round(ratio_risk, 2),
                "signal_effect_pct": round(effect * 100),
                "level": roles.severity(ratio_risk) if effect >= roles.SIGNAL_EFFECT_MIN else "normal",
                "actual": None if pd.isna(actual) else round(float(actual)),
            })
    return pd.DataFrame(rows)


DATA_GAP_SHARE = 0.05  # an actual under 5% of a normal day is a closure or a data gap, not a crowd level


def score(rows: list[tuple[float, float, float, float]]) -> dict | None:
    """WAPE and q10-q90 coverage of (actual, q50, q10, q90) rows."""
    if not rows:
        return None
    values = np.asarray(rows, dtype=float)
    actual, median, low, high = values.T
    return {"n": len(values), "wape_pct": round(100 * float(np.abs(actual - median).sum() / actual.sum()), 1),
            "coverage_pct": round(100 * float(((actual >= low) & (actual <= high)).mean()))}


def replay_accuracy(baseline: pd.DataFrame, scenario: pd.DataFrame, signal: Signal, signal_days: list,
                    history: pd.DataFrame) -> dict:
    """Forecast vs what really happened over the forecast window (the days IDFM has published).

    The baseline (the model alone) is scored on every day. The scenario is scored only for an event, the one signal
    that really happened on the replayed day; a weather change or an accident is a what-if on a past day."""
    signal_set = {str(d) for d in signal_days}
    all_rows, with_rows, without_rows, gaps = [], [], [], []
    for (_, base), (_, scen) in zip(baseline.iterrows(), scenario.iterrows()):
        actual = history[base["station_id"]].get(pd.Timestamp(base["target_day"]), np.nan)
        if pd.isna(actual):
            continue
        if actual < DATA_GAP_SHARE * base["normal_entries"]:
            gaps.append({"station": base["station_name"], "day": str(base["target_day"]), "actual": int(actual)})
            continue
        all_rows.append((actual, base["q50"], base["q10"], base["q90"]))
        if signal.kind == "event" and str(base["target_day"]) in signal_set:
            without_rows.append((actual, base["q50"], base["q10"], base["q90"]))
            with_rows.append((actual, scen["q50"], scen["q10"], scen["q90"]))
    return {"days_scored": len(all_rows), "data_gaps": gaps, "baseline": score(all_rows),
            "signal_days_with": score(with_rows), "signal_days_without": score(without_rows)}


def size_options(kind: str, row: pd.Series) -> list[dict]:
    """The action sized to cover the risk quantile, and at the median (docs/contracts.md)."""
    per_unit = roles.PLANNING_RULES.get(kind)
    if not per_unit:
        return []
    options = []
    for cover, entries in ((row["risk_q"], row["risk_entries"]), ("q50", row["q50"])):
        extra = max(0, int(entries) - int(row["normal"]))
        options.append({"cover": cover, "extra_entries": extra, "units": math.ceil(extra / per_unit) if extra else 0})
    return options


def worst_rows(impact: pd.DataFrame) -> pd.DataFrame:
    return impact.sort_values("ratio_risk", ascending=False).drop_duplicates("station_id")


def make_proposal(kind: str, rows: pd.DataFrame, title: str, details: str, why: str) -> dict:
    action = roles.ACTIONS[kind]
    first = rows.iloc[0]
    return {
        "kind": kind, "label": action["label"], "acts": action["acts"], "approval": action["approval"],
        "station_ids": rows["station_id"].tolist(), "stations": rows["station"].tolist(),
        "day": first["day"], "level": first["level"], "title": title, "details": details, "why": why,
        "options": size_options(kind, first), "recommended": first["risk_q"],
    }


def rule_drafts(signal: Signal, impact: pd.DataFrame) -> list[dict]:
    """Deterministic proposals from the catalogue; also the fallback when Mistral is unavailable."""
    rows = worst_rows(impact)
    above = rows[rows["level"] != "normal"]
    if above.empty:
        top = rows.sort_values("signal_effect_pct", ascending=False).iloc[[0]]
        row = top.iloc[0]
        return [make_proposal(
            "monitor", top, f"Monitor {signal.venue} stations and re-forecast",
            f"The signal's biggest effect on the median is {row['signal_effect_pct']:+d}% ({row['station']}), under "
            f"the {roles.SIGNAL_EFFECT_MIN:.0%} bar: no outward action, re-forecast when the signal changes.",
            f"{signal.title}: median {row['q50']:,} entries vs {row['baseline_q50']:,} without it; "
            f"a normal day is {row['normal']:,}.")]
    proposals = []
    names = ", ".join(above["station"])
    first = above.iloc[0]
    proposals.append(make_proposal(
        "broadcast", above, f"Advise travelers about crowds at {names}",
        f"Screens and app at {names} on {first['day']}: suggest nearby stations or another time.",
        f"{signal.title}: up to {first['ratio_risk']}× a normal day at {first['station']} ({first['risk_q']})."))
    for _, row in above.iterrows():
        one = above[above["station_id"] == row["station_id"]]
        if "staff" in roles.allowed_actions(row["level"]):
            option = size_options("staff", row)[0]
            proposals.append(make_proposal(
                "staff", one, f"{option['units']} extra agents at {row['station']}",
                f"Cover the {row['risk_q']}: {option['units']} agents for {option['extra_entries']:,} extra entries.",
                f"{row['risk_q']} {row['risk_entries']:,} entries vs {row['normal']:,} on a normal day."))
    if "extra_trains" in roles.allowed_actions(first["level"]):
        option = size_options("extra_trains", first)[0]
        proposals.append(make_proposal(
            "extra_trains", above.iloc[[0]], f"Request {option['units']} extra trains serving {first['station']}",
            f"Traffic control adds {option['units']} trains around the peak at {first['station']}.",
            f"{option['extra_entries']:,} extra entries at the {first['risk_q']}."))
    if "crowd_control" in roles.allowed_actions(first["level"]):
        proposals.append(make_proposal(
            "crowd_control", above.iloc[[0]], f"Queue lines and one-way flows at {first['station']}",
            f"Station manager and security set up queues at the {first['station']} entrances.",
            f"{first['ratio_risk']}× a normal day at the {first['risk_q']}: critical level."))
    return proposals[:6]


def draft_facts(signal: Signal, impact: pd.DataFrame) -> dict:
    rows = worst_rows(impact)
    return {
        "signal": signal.as_dict(),
        "thresholds": {name: value for name, value in roles.SEVERITY_LEVELS},
        "stations": [
            {**{k: row[k] for k in ("station_id", "station", "day", "normal", "baseline_q50", "q50", "risk_q",
                                    "risk_entries", "ratio_q50", "ratio_risk", "signal_effect_pct", "level")},
             "allowed_kinds": roles.allowed_actions(row["level"]),
             "sizing": {kind: size_options(kind, row) for kind in roles.PLANNING_RULES}}
            for _, row in rows.iterrows()
        ],
    }


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def check_drafts(drafts: list[dict], signal: Signal, impact: pd.DataFrame, facts: dict) -> tuple[list[dict], int]:
    """Keep drafts whose kind is allowed for every named station and whose numbers all come from the facts."""
    known_numbers = numbers_in(json.dumps(facts, default=str))
    rows = worst_rows(impact).set_index("station_id")
    kept, rejected = [], 0
    for draft in drafts[:6]:
        kind = draft.get("kind")
        station_ids = [s for s in draft.get("station_ids", []) if s in rows.index] or [rows.index[0]]
        text = " ".join(str(draft.get(k, "")) for k in ("title", "details", "why"))
        allowed = kind in roles.ACTIONS and all(kind in roles.allowed_actions(rows.loc[s, "level"]) for s in station_ids)
        if not allowed or not numbers_in(text) <= known_numbers:
            rejected += 1
            continue
        chosen = rows.loc[station_ids].reset_index()
        kept.append(make_proposal(kind, chosen, draft.get("title", ""), draft.get("details", ""), draft.get("why", "")))
    return kept, rejected


def _text(content) -> str:
    """Large 4 returns chunks (thinking, then text); other models return a string."""
    if isinstance(content, str):
        return content
    return "".join(getattr(chunk, "text", "") for chunk in content or [] if getattr(chunk, "type", "") == "text")


@observe(name="mistral.draft", as_type="generation", capture_input=False, capture_output=False)
def mistral_draft(facts: dict) -> dict:
    from mistralai.client import Mistral

    messages = [{"role": "system", "content": DRAFT_PROMPT},
                {"role": "user", "content": json.dumps(facts, default=str, ensure_ascii=False)}]
    started = time.perf_counter()
    response = Mistral(api_key=env("MISTRAL_API_KEY"), timeout_ms=90_000).chat.complete(
        model=MISTRAL_MODEL, messages=messages, temperature=0.1, max_tokens=8000,
        response_format={"type": "json_object"})
    text = _text(response.choices[0].message.content).strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    usage = response.usage
    get_client().update_current_generation(
        model=MISTRAL_MODEL, input=messages, output=text,
        usage_details={"input": usage.prompt_tokens or 0, "output": usage.completion_tokens or 0},
        metadata={"seconds": round(time.perf_counter() - started, 1)})
    return json.loads(text)


def default_summary(signal: Signal, impact: pd.DataFrame) -> str:
    top = worst_rows(impact).iloc[0]
    return (f"{signal.title}: the worst station is {top['station']} at {top['ratio_risk']}× a normal day "
            f"({top['risk_q']}), level {top['level']}.")


def store_run(run: dict, signal: Signal) -> None:
    store_forecasts(run["baseline"], run["run_id"], purpose=f"baseline:{signal.kind}", trace_id=run["trace_id"])
    purpose = "scenario_rule:accident" if signal.kind == "accident" else f"scenario:{signal.kind}"
    store_forecasts(run["scenario"], run["run_id"], purpose=purpose, trace_id=run["trace_id"])
    db.run_sql_file("sql_derek/control_room.sql")
    now = datetime.now(timezone.utc)
    outputs = {
        "signal": run["signal"], "plan": run["plan"], "steps": run["steps"],
        "impact": run["impact"].to_dict("records"), "accuracy": run["accuracy"],
        "proposals": [{k: v for k, v in p.items()} for p in run["proposals"]],
        "run_summary": {"run_id": run["run_id"], "trigger": signal.title, "drafted_by": run["drafted_by"],
                        "summary": run["summary"], "langfuse_trace_url": run["trace_url"]},
    }
    rows = pd.DataFrame([
        {"run_id": run["run_id"], "agent": agent, "ts": now, "payload": json.dumps(payload, default=str, ensure_ascii=False)}
        for agent, payload in outputs.items()
    ])
    db.insert_df("agent_outputs", rows)
