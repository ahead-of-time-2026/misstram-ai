"""Live demo (`make demo`): one agent run on tonight's match with an injected metro incident.

Prints the incident, the orchestrator's plan, each step, the SQL and Timestral calls, the decision with its range and
the Langfuse trace of this exact run with latency and cost. Runs on the real modules (USE_STUBS=false).
Default: operator side, line 9 closed. `--side traveler` answers a route request instead; `--line`, `--from-station`
and `--to-station` change the incident.
"""
import argparse
import os

os.environ["USE_STUBS"] = "false"

from datetime import date, datetime, timedelta, timezone  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from agents import get_run_summary, run_operator, run_traveler  # noqa: E402
from api import store  # noqa: E402
from common.clickhouse import get_client, query_df  # noqa: E402
from forecast.service import load_forecaster  # noqa: E402

PARIS = ZoneInfo("Europe/Paris")
VENUE = "Parc des Princes"
DEMO_SOURCE = "demo-scenario"
ORIGIN, DESTINATION = "Porte de Saint-Cloud", "Châtelet"
DISRUPTION = {"line": "9", "from_station": "Michel-Ange - Molitor", "to_station": "Porte de Saint-Cloud"}


def ensure_match(day: date) -> dict:
    """Return tonight's PSG match at Parc des Princes; seed a labelled demo row when none is stored.

    The demo row reuses the kick-off time and attendance of the last sourced PSG league match in `events_history`
    (no number is made up). Its title says it is a demo scenario.
    """
    found = query_df("SELECT title, start_ts, end_ts, size, source FROM events_upcoming "
                     "WHERE venue = {v:String} AND toDate(start_ts) = {d:Date} ORDER BY start_ts LIMIT 1",
                     {"v": VENUE, "d": day})
    if not found.empty:
        return found.iloc[0].to_dict()
    ref = query_df("SELECT title, start_ts, end_ts, size, source FROM events_history "
                   "WHERE venue = {v:String} AND size > 0 ORDER BY start_ts DESC LIMIT 1", {"v": VENUE}).iloc[0]
    # events_history keeps Paris time; events_upcoming stores UTC (like sources/events.load_upcoming).
    start = datetime.combine(day, ref.start_ts.time(), PARIS).astimezone(timezone.utc).replace(tzinfo=None)
    end = start + (ref.end_ts - ref.start_ts)
    ids = query_df("SELECT station_id FROM venue_stations WHERE venue = {v:String}", {"v": VENUE}).station_id.tolist()
    row = [f"demo-psg-{day}", VENUE, "PSG match (demo scenario)", start, end, int(ref["size"]),
           [int(i) for i in ids], f"{DEMO_SOURCE}: attendance and kick-off of {ref.title} ({ref.source})"]
    get_client().insert("events_upcoming", [row], column_names=[
        "event_id", "venue", "title", "start_ts", "end_ts", "size", "station_ids", "source"])
    return dict(zip(["event_id", "venue", "title", "start_ts", "end_ts", "size", "station_ids", "source"], row))


def paris_time(value) -> datetime:
    """Stored UTC (naive) -> Paris time."""
    value = value.to_pydatetime() if hasattr(value, "to_pydatetime") else value
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).astimezone(PARIS)


def coords(name: str) -> dict:
    row = query_df("SELECT lat, lon FROM stations WHERE name = {n:String} LIMIT 1", {"n": name}).iloc[0]
    return {"lat": float(row.lat), "lon": float(row.lon)}


def check_station(name: str) -> None:
    if query_df("SELECT 1 FROM stations WHERE name = {n:String} LIMIT 1", {"n": name}).empty:
        raise SystemExit(f"Unknown station: {name!r} (use the exact name of the `stations` table)")


def show_run(run_id: str) -> None:
    summary = get_run_summary(run_id)
    if summary is None:
        print("No run summary found.")
        return
    print("\nPlan of the orchestrator")
    for number, item in enumerate(summary.plan, 1):
        print(f"  {number}. " + " - ".join(str(v) for v in item.model_dump().values() if v))
    print("\nSteps")
    for step in summary.steps:
        print(f"  {step.agent:<13} {step.tool:<45} {step.duration_ms / 1000:5.1f} s")
    call = next((s for s in summary.steps if s.timestral_call), None)
    if call:
        print(f"\nTimestral call\n{call.timestral_call}")
    sql = call.sql if call and call.sql else next((s.sql for s in summary.steps if s.sql), None)
    if sql:
        print(f"\nSQL (first lines, full text in the trace)\n" + "\n".join(sql.strip().splitlines()[:15]))
    print(f"\nrun_id:   {run_id}\nlatency:  {summary.latency_ms / 1000:.1f} s\ncost:     {summary.cost_usd:.4f} USD"
          f"\nLangfuse: {summary.langfuse_trace_url or '-'}")


def show_route(response) -> None:
    print("\nDecision")
    for item in response.itineraries:
        print(f"  #{item.rank} {item.summary} - arrival {item.arrival_scheduled} - crowd "
              f"{item.crowd_score.q50:.2f}x normal (median), up to {item.crowd_score.q90:.2f}x (q90)")
    if response.uncertain:
        print(f"  question: {response.question}")


def show_proposals(proposals) -> None:
    print("\nDecision (waiting for human approval)")
    for p in proposals:
        print(f"  [{p.kind}] {p.title}\n      {p.forecast.station}: {p.forecast.ratio_q50}x normal (median), "
              f"{p.forecast.ratio_q90}x (q90)")
        for o in p.options:
            print(f"      {o.cover}: {o.action} ({o.expected_entries} entries/h)")


def main() -> None:
    parser = argparse.ArgumentParser(description="One live demo run")
    parser.add_argument("--side", choices=["operator", "traveler"], default="operator")
    parser.add_argument("--line", default=DISRUPTION["line"])
    parser.add_argument("--from-station", default=DISRUPTION["from_station"])
    parser.add_argument("--to-station", default=DISRUPTION["to_station"])
    parser.add_argument("--now", action="store_true", help="do not wait for Enter")
    args = parser.parse_args()
    check_station(args.from_station)
    check_station(args.to_station)

    print("Loading Timestral...", flush=True)
    load_forecaster("mistralai/Timestral-209M")
    if not args.now:
        input("Ready. Press Enter to inject the incident and run the agents.")

    today = date.today()
    depart_at = datetime.combine(today, datetime.strptime("22:50", "%H:%M").time())
    match = ensure_match(today)
    start, end = (paris_time(match["start_ts"]), paris_time(match["end_ts"]))
    print(f"Event: {match['title']} at {VENUE}, {start:%H:%M}-{end:%H:%M} Paris time ({match['source']})")

    # Start from a clean state: earlier injected incidents would otherwise still be active.
    get_client().command("DELETE FROM disruptions WHERE source = 'injected'")
    print(f"Incident: line {args.line} disrupted between {args.from_station} and {args.to_station}")
    store.save_disruption(args.line, args.from_station, args.to_station, datetime.now(timezone.utc))
    print("Running the agents (about a minute)...", flush=True)

    if args.side == "traveler":
        response = run_traveler({"from": coords(ORIGIN), "to": coords(DESTINATION),
                                 "depart_at": depart_at.isoformat()})
        show_run(response.run_id)
        show_route(response)
        return
    proposals = run_operator({"start": depart_at.isoformat(),
                              "end": (depart_at + timedelta(hours=1)).isoformat(),
                              "reason": f"Line {args.line} disrupted after the match"})
    for p in proposals:
        store.save_agent_output(p.run_id, "operator_proposal", p.model_dump())  # listed by the operator view
    show_run(proposals[0].run_id)
    show_proposals(proposals)


if __name__ == "__main__":
    main()
