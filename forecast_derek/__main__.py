"""Forecast daily entries from the command line (one Langfuse trace per run).

    python -m forecast_derek --venue "Accor Arena" --start 2026-12-05 --days 7
    python -m forecast_derek --all-venues --start 2026-12-05 --days 7 --store
"""

from __future__ import annotations

import argparse
import time
from datetime import date

import pandas as pd
from langfuse import get_client

from .config import TIMESTRAL_MODEL
from .run import forecast_run
from .stations import VENUE_STATION_IDS, VENUE_STATIONS


def main() -> None:
    parser = argparse.ArgumentParser(description="Timestral forecast of daily entries per station")
    parser.add_argument("--stations", nargs="*", default=[], help="IDFM id_zdc codes")
    parser.add_argument("--venue", choices=sorted(VENUE_STATIONS), help="all stations serving this venue")
    parser.add_argument("--all-venues", action="store_true", help="every station next to a big venue")
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="first target day")
    parser.add_argument("--days", type=int, default=7, help="number of target days")
    parser.add_argument("--model", default=TIMESTRAL_MODEL)
    parser.add_argument("--no-events", action="store_true", help="leave out the event covariate")
    parser.add_argument("--no-calendar", action="store_true", help="leave out calendar covariates")
    parser.add_argument("--store", action="store_true", help="write the rows to ClickHouse `forecasts`")
    args = parser.parse_args()

    station_ids = list(args.stations)
    station_ids += list(VENUE_STATIONS[args.venue]) if args.venue else []
    station_ids += VENUE_STATION_IDS if args.all_venues else []
    station_ids = list(dict.fromkeys(station_ids))  # unique, order kept
    if not station_ids:
        parser.error("give --stations, --venue or --all-venues")

    started = time.perf_counter()
    run_id, frame, trace_id = forecast_run(
        station_ids,
        args.start,
        args.days,
        with_events=not args.no_events,
        with_calendar=not args.no_calendar,
        model=args.model,
        store=args.store,
    )
    seconds = time.perf_counter() - started

    print(f"model {args.model} · origin {frame['origin_day'].iloc[0]} · covariates {frame['covariates_used'].iloc[0]}")
    print(f"{len(station_ids)} station(s) in {seconds:.1f}s\n")
    columns = ["station_name", "target_day", "horizon", "normal_entries", "q10", "q50", "q90"]
    with pd.option_context("display.width", 140, "display.float_format", "{:,.0f}".format):
        print(frame[columns].to_string(index=False))

    if args.store:
        print(f"\nstored in ClickHouse `forecasts`, run_id {run_id}")
    get_client().flush()
    if trace_id:
        print(f"Langfuse trace: {get_client().get_trace_url(trace_id=trace_id)}")


if __name__ == "__main__":
    main()
