"""Demo scenario (`make demo`): PSG match at Parc des Princes tonight, then line 9 disrupted.

1. Make sure tonight's match is in `events_upcoming` (a clearly labelled demo row when the live source has none).
2. Traveler request Porte de Saint-Cloud -> Châtelet at 22:50.
3. Inject "line 9 disrupted between Michel-Ange - Molitor and Porte de Saint-Cloud" and run the request again.
4. Operator run on the same hour: proposals with the q90 and median options.
Prints run ids, Langfuse trace URLs, latency and cost. Runs on the real modules (USE_STUBS=false).
"""
import os

os.environ["USE_STUBS"] = "false"

import time  # noqa: E402
from datetime import date, datetime, timedelta, timezone  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from agents import get_run_summary, run_operator, run_traveler  # noqa: E402
from api import store  # noqa: E402
from common.clickhouse import get_client, query_df  # noqa: E402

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


def show_run(label: str, run_id: str, seconds: float) -> None:
    summary = get_run_summary(run_id)
    cost = summary.cost_usd if summary else 0.0
    print(f"  run_id: {run_id}\n  latency: {seconds:.1f} s   cost: {cost:.4f} USD")
    print(f"  Langfuse: {summary.langfuse_trace_url if summary else '-'}")
    if summary:
        slow = sorted(summary.steps, key=lambda s: s.duration_ms, reverse=True)[:3]
        print("  slowest steps: " + ", ".join(f"{s.agent}.{s.tool} {s.duration_ms / 1000:.1f}s" for s in slow))


def show_route(response) -> None:
    for item in response.itineraries:
        print(f"  #{item.rank} {item.summary} - arrival {item.arrival_scheduled} - crowd up to "
              f"{item.crowd_score.q90:.2f}x normal (median {item.crowd_score.q50:.2f}x)")
    if response.uncertain:
        print(f"  question: {response.question}")


def main() -> None:
    today = date.today()
    depart_at = datetime.combine(today, datetime.strptime("22:50", "%H:%M").time())
    match = ensure_match(today)
    start, end = (paris_time(match["start_ts"]), paris_time(match["end_ts"]))
    print(f"Event: {match['title']} at {VENUE}, {start:%H:%M}-{end:%H:%M} Paris time ({match['source']})")
    weather = query_df("SELECT rain_mm FROM weather_daily FINAL WHERE day = {d:Date}", {"d": today})
    rain = float(weather.rain_mm.iloc[0]) if not weather.empty else 0.0
    print(f"Weather forecast: {'rain ' + format(rain, 'g') + ' mm' if rain > 0 else 'no rain forecast'}")

    # Start from a clean state: earlier injected incidents would otherwise still be active.
    get_client().command("DELETE FROM disruptions WHERE source = 'injected'")
    request = {"from": coords(ORIGIN), "to": coords(DESTINATION), "depart_at": depart_at.isoformat()}

    print(f"\n1) Traveler: {ORIGIN} -> {DESTINATION}, departure {depart_at:%H:%M}")
    began = time.perf_counter()
    before = run_traveler(request)
    show_route(before)
    show_run("before", before.run_id, time.perf_counter() - began)

    print(f"\n2) Incident: line {DISRUPTION['line']} disrupted between {DISRUPTION['from_station']} "
          f"and {DISRUPTION['to_station']}")
    store.save_disruption(DISRUPTION["line"], DISRUPTION["from_station"], DISRUPTION["to_station"],
                          datetime.now(timezone.utc))
    began = time.perf_counter()
    after = run_traveler(request)
    show_route(after)
    show_run("after", after.run_id, time.perf_counter() - began)
    changed = [i.summary for i in before.itineraries] != [i.summary for i in after.itineraries]
    print(f"  ranking changed: {changed}")

    print(f"\n3) Operator: {depart_at:%H:%M}-{depart_at + timedelta(hours=1):%H:%M}")
    began = time.perf_counter()
    proposals = run_operator({"start": depart_at.isoformat(),
                              "end": (depart_at + timedelta(hours=1)).isoformat(),
                              "reason": "Line 9 disrupted after the match"})
    for p in proposals:
        store.save_agent_output(p.run_id, "operator_proposal", p.model_dump())  # listed by the operator view
        options = "; ".join(f"{o.cover}: {o.action} ({o.expected_entries} entries/h)" for o in p.options)
        print(f"  [{p.kind}] {p.title} - {p.forecast.station} {p.forecast.ratio_q50}x (median) "
              f"to {p.forecast.ratio_q90}x (q90) - {options}")
    if proposals:
        show_run("operator", proposals[0].run_id, time.perf_counter() - began)


if __name__ == "__main__":
    main()
