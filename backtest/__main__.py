"""Backtest from the command line, on any window (judges may pick one live).

    python -m backtest --start 2026-04-01 --end 2026-06-30
    python -m backtest --venue "Accor Arena" --start 2026-01-01 --end 2026-06-30 --horizon 7
"""

from __future__ import annotations

import argparse
import time
from datetime import date

import pandas as pd

from forecast.config import DATA_DIR, TIMESTRAL_MODEL
from forecast.stations import STATION_NAMES, VENUE_STATION_IDS, VENUE_STATIONS

from .metrics import summary_table, worst_misses
from .run import run_backtest


def main() -> None:
    parser = argparse.ArgumentParser(description="Rolling-origin backtest: Timestral vs seasonal-naive")
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="first held-out day")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="last held-out day")
    parser.add_argument("--horizon", type=int, default=7, help="days forecast from each origin")
    parser.add_argument("--stations", nargs="*", default=[], help="IDFM id_zdc codes (default: all venue stations)")
    parser.add_argument("--venue", choices=sorted(VENUE_STATIONS))
    parser.add_argument("--model", default=TIMESTRAL_MODEL)
    args = parser.parse_args()

    station_ids = list(args.stations) + (list(VENUE_STATIONS[args.venue]) if args.venue else [])
    station_ids = station_ids or VENUE_STATION_IDS

    started = time.perf_counter()
    result = run_backtest(station_ids, args.start, args.end, args.horizon, args.model)
    seconds = time.perf_counter() - started

    print(f"Backtest {args.start} → {args.end}, horizon {args.horizon} days, {len(station_ids)} stations, "
          f"model {args.model}, {seconds:.0f}s\n")
    pd.set_option("display.width", 160)
    table = summary_table(result)
    naive_wape = table.loc["seasonal_naive", "wape"]
    table["skill_vs_naive"] = 1 - table["wape"] / naive_wape
    print("Overall (wape = sum|error| / sum actual; coverage = share of actuals inside q10–q90)")
    print(table.to_string(float_format="{:,.3f}".format), "\n")

    if result["is_event_day"].any():
        print("Event days only")
        print(summary_table(result[result["is_event_day"]]).to_string(float_format="{:,.3f}".format), "\n")

    best = table.drop(index="seasonal_naive")["wape"].idxmin()
    misses = worst_misses(result[result["variant"] == best])
    misses["station_name"] = misses["station_id"].map(STATION_NAMES)
    print(f"Worst misses of {best}")
    columns = ["station_name", "target_day", "actual", "q10", "q50", "q90", "error_pct", "outside_band"]
    print(misses[columns].to_string(index=False, float_format="{:,.0f}".format))

    out = DATA_DIR / "backtest" / f"{result['backtest_id'].iloc[0]}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(out, index=False)
    print(f"\nrows saved to {out.relative_to(DATA_DIR.parent)}")


if __name__ == "__main__":
    main()
