"""Replace the map's forecasts with a Timestral run of this repository, stored in ClickHouse and traced in Langfuse.

    uv run python -m web.scripts.refresh_forecasts [--model 28M]

Forecasts every station of web/public/data/stations.json for the 14 days after the last ridership day,
writes the rows to `forecasts` (forecast.service), then copies q10/q50/q90 back into stations.json.
"""
import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from common import clickhouse
from forecast.service import forecast_station_days

DATA = Path(__file__).resolve().parent.parent / "public" / "data"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--model", default="28M")
    args = p.parse_args()
    stations = json.loads((DATA / "stations.json").read_text())
    summary = json.loads((DATA / "summary.json").read_text())
    start = date.fromisoformat(summary["forecast_dates"][0])
    days = len(summary["forecast_dates"])
    run_id = forecast_station_days([s["id"] for s in stations], start, days, with_events=True, model=args.model)
    rows = clickhouse.query_df(
        "SELECT toString(station_id) AS id, target_day, q10, q50, q90 FROM forecasts "
        "WHERE run_id = {r:String} AND has(covariates_used, 'event_flag') ORDER BY id, target_day", {"r": run_id})
    by_id = {sid: g for sid, g in rows.groupby("id")}
    for s in stations:
        g = by_id[s["id"]]
        s["forecast"] = {q: [round(float(v)) for v in g[q]] for q in ("q10", "q50", "q90")}
    summary["model"] = f"mistralai/Timestral-{args.model}"
    summary["forecast_run_id"] = run_id
    assert [str(d) for d in rows["target_day"].unique()] == [str(start + timedelta(days=i)) for i in range(days)]
    (DATA / "stations.json").write_text(json.dumps(stations, ensure_ascii=False, separators=(",", ":")))
    (DATA / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"run_id {run_id}: {len(stations)} stations, {start} + {days} days")


if __name__ == "__main__":
    main()
