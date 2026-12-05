"""Run every scenario, score it (rules + judge) in Langfuse, store results in ClickHouse, write evals/results.md.

Usage: uv run python -m evals.run [--only name1,name2]
"""
import argparse
import logging
import time
import uuid
from datetime import timedelta
from pathlib import Path

from agents import get_run_summary, run_operator, run_traveler
from common import config, tracing
from common.clickhouse import get_client
from common.models import RouteRequest
from evals import judge, rule_checks
from evals.scenarios import DISRUPTION_L9, SCENARIOS, Scenario, forced_inputs

SQL_FILE = Path(__file__).parent.parent / "sql" / "020_evals.sql"
RESULTS_FILE = Path(__file__).parent / "results.md"
FROM_POINT, TO_POINT = {"lat": 48.84, "lon": 2.38}, {"lat": 48.87, "lon": 2.30}


def run_scenario(scenario: Scenario):
    """Run the agents for one scenario. Returns the answer and the run id."""
    with forced_inputs(scenario):
        if scenario.side == "traveler":
            request = RouteRequest.model_validate({"from": FROM_POINT, "to": TO_POINT, "depart_at": scenario.at})
            answer = run_traveler(request)
            return answer, answer.run_id
        answer = run_operator({"start": scenario.at - timedelta(minutes=15), "end": scenario.at + timedelta(hours=1),
                               "reason": "Scenario check"})
        return answer, (answer[0].run_id if answer else None)


def trace_id_of(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1] if url else ""


def score_scenario(scenario: Scenario) -> dict:
    answer, run_id = run_scenario(scenario)
    summary = get_run_summary(run_id) if run_id else None
    if scenario.side == "traveler":
        rules = rule_checks.check_traveler(answer, {DISRUPTION_L9["line"]} if scenario.disruption else set())
    else:
        rules = rule_checks.check_operator(answer)
    verdict, judge_cost = judge.judge(scenario.side, scenario.description, answer)
    scores = {**rules, "judge": verdict.score}
    trace_id = trace_id_of(summary.langfuse_trace_url) if summary else ""
    client = tracing.get_langfuse()
    if client is not None and trace_id:
        for name, value in scores.items():
            client.create_score(trace_id=trace_id, name=name, value=float(value),
                                comment=verdict.reason if name == "judge" else None)
    return {"scenario": scenario.name, "side": scenario.side, "run_id": run_id or "", "trace_id": trace_id,
            "trace_url": summary.langfuse_trace_url if summary else "", "rules": rules, "judge": verdict.score,
            "reason": verdict.reason, "latency_ms": summary.latency_ms if summary else 0,
            "cost_eur": summary.cost_eur if summary else 0.0, "judge_cost_eur": judge_cost}


def score_with_retry(scenario: Scenario, attempts: int = 3) -> dict | None:
    """Retry a scenario after transient API errors; skip it (and say so) when it keeps failing."""
    for attempt in range(1, attempts + 1):
        try:
            return score_scenario(scenario)
        except Exception as error:
            logging.warning("%s failed (attempt %d/%d): %s", scenario.name, attempt, attempts, str(error)[:160])
            time.sleep(30)
    return None


def store(results: list[dict]) -> None:
    client = get_client()
    for statement in SQL_FILE.read_text().split(";"):
        if statement.strip():
            client.command(statement)
    batch_id = str(uuid.uuid4())
    rows = [[batch_id, r["scenario"], r["side"], r["run_id"], r["trace_id"],
             {**{k: float(v) for k, v in r["rules"].items()}, "judge": float(r["judge"])}, float(r["judge"]),
             r["reason"], r["latency_ms"], r["cost_eur"], r["judge_cost_eur"], int(config.USE_STUBS)]
            for r in results]
    client.insert("eval_results", rows, column_names=[
        "eval_id", "scenario", "side", "run_id", "trace_id", "scores", "judge_score", "judge_reason", "latency_ms",
        "cost_eur", "judge_cost_eur", "use_stubs"])


def write_markdown(results: list[dict]) -> None:
    mode = "stub crowd numbers (USE_STUBS=true)" if config.USE_STUBS else "live Timestral forecasts"
    lines = [f"# Scenario results\n\nMode: {mode}. Rule checks are 0/1; the judge scores 1-5 "
             "(small Mistral model). Run cost covers the agents only; judge cost is separate.\n",
             "| Scenario | Side | Disrupted leg avoided | All pending | Range shown | Judge (1-5) "
             "| Latency (s) | Run cost (EUR) | Judge cost (EUR) |", "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        rules = r["rules"]
        lines.append(f"| {r['scenario']} | {r['side']} | {rules.get('rule_no_disrupted_leg', '-')} "
                     f"| {rules.get('rule_all_pending', '-')} | {rules.get('rule_range_shown', '-')} | {r['judge']} "
                     f"| {r['latency_ms'] / 1000:.1f} | {r['cost_eur']:.4f} | {r['judge_cost_eur']:.5f} |")
    count = len(results)
    lines.append(f"\nAverage judge score: {sum(r['judge'] for r in results) / count:.2f}. "
                 f"Total run cost: {sum(r['cost_eur'] for r in results):.4f} EUR.\n")
    lines.append("## Judge comments\n")
    lines += [f"- {r['scenario']}: {r['reason']} ([trace]({r['trace_url']}))" for r in results]
    RESULTS_FILE.write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    names = set(filter(None, parser.parse_args().only.split(",")))
    results = []
    for scenario in SCENARIOS:
        if names and scenario.name not in names:
            continue
        result = score_with_retry(scenario)
        if result is None:
            continue
        print(result["scenario"], result["rules"], result["judge"], f"{result['latency_ms']}ms", flush=True)
        results.append(result)
    tracing.flush()
    store(results)
    write_markdown(results)


if __name__ == "__main__":
    main()
