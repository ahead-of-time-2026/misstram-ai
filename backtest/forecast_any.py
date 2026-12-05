"""Forecast any daily series with Timestral (judges' holdout), whatever its format.

    uv run python -m backtest.forecast_any --csv holdout.csv --id-col store --time-col date --value-col sales --horizon 14
    uv run python -m backtest.forecast_any --table my_table --id-col id --time-col day --value-col value --horizon 14

Rows up to `--cutoff` (default: the last timestamp) are the context. If the file also holds the days after
the cutoff, they are used as actuals and the error is printed. Forecasts are written to `forecasts`
(with created_at and model_size); non-numeric ids are mapped to integers, the mapping is printed and
stored in `agent_outputs`.
"""
import argparse
import json
import re
import uuid
from datetime import timedelta

import numpy as np
import pandas as pd

from backtest.forecasting import forecast_batch
from backtest.metrics import QUANTILE_COLUMNS, score
from common import clickhouse
from common.tracing import flush, span
from forecast.service import load_forecaster, model_size

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def read_series(args) -> pd.DataFrame:
    if args.csv:
        raw = pd.read_csv(args.csv)
    else:
        for name in (args.table, args.id_col, args.time_col, args.value_col):
            if not IDENT.match(name):
                raise SystemExit(f"invalid identifier: {name}")
        raw = clickhouse.query_df(f"SELECT {args.id_col}, {args.time_col}, {args.value_col} FROM {args.table}")
    frame = raw[[args.id_col, args.time_col, args.value_col]].copy()
    frame.columns = ["id", "day", "value"]
    frame["day"] = pd.to_datetime(frame["day"]).dt.normalize()
    return frame.groupby(["id", "day"], as_index=False)["value"].sum()


def main() -> None:
    p = argparse.ArgumentParser(prog="forecast_any", description=__doc__.split("\n")[0])
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv")
    source.add_argument("--table")
    p.add_argument("--id-col", required=True)
    p.add_argument("--time-col", required=True)
    p.add_argument("--value-col", required=True)
    p.add_argument("--horizon", type=int, required=True, help="days to forecast after the cutoff")
    p.add_argument("--cutoff", help="last context day, YYYY-MM-DD (default: last day in the data)")
    p.add_argument("--model", default="28M")
    p.add_argument("--no-store", action="store_true")
    args = p.parse_args()

    data = read_series(args)
    cutoff = pd.Timestamp(args.cutoff) if args.cutoff else data["day"].max()
    codes_map = {}
    numeric = pd.to_numeric(data["id"], errors="coerce")
    if numeric.notna().all() and (numeric >= 0).all() and (numeric == numeric.round()).all():
        data["sid"] = numeric.astype(int)
    else:
        data["sid"], uniques = pd.factorize(data["id"])
        codes_map = {int(i): str(u) for i, u in enumerate(uniques)}
        print("id mapping:", json.dumps(codes_map))
    ids = sorted(data["sid"].unique())
    days = pd.date_range(data["day"].min(), cutoff + timedelta(days=args.horizon))
    t = (cutoff - days[0]).days + 1
    wide = data.pivot_table(index="sid", columns="day", values="value", aggfunc="sum").reindex(index=ids, columns=days)
    ctx = wide.iloc[:, :t].to_numpy(dtype=np.float32)
    codes = np.tile(days.dayofweek.to_numpy(dtype=np.float64), (len(ids), 1, 1))

    run_id = str(uuid.uuid4())
    with span("forecast_any", input={"run_id": run_id, "series": len(ids), "context": t, "horizon": args.horizon}):
        quantiles = forecast_batch(load_forecaster(args.model), ctx, args.horizon, None, codes,
                                   {"model_size": model_size(args.model), "source": args.csv or args.table})
    rows = []
    for i, sid in enumerate(ids):
        for h in range(args.horizon):
            rows.append({"run_id": run_id, "model_size": model_size(args.model), "covariates_used": ["day_of_week"],
                         "source": "timestral", "station_id": sid,
                         "target_day": (cutoff + timedelta(days=h + 1)).date(), "target_hour": None,
                         "horizon": h + 1, **dict(zip(QUANTILE_COLUMNS, quantiles[i, h].astype(float)))})
    forecasts = pd.DataFrame(rows)
    if not args.no_store:
        clickhouse.insert_df("forecasts", forecasts)
        if codes_map:
            clickhouse.insert_df("agent_outputs", pd.DataFrame(
                [{"run_id": run_id, "agent": "forecast_any", "payload": json.dumps({"id_mapping": codes_map})}]))
    print(f"run_id {run_id}: {len(forecasts)} forecast rows" + ("" if not args.no_store else " (not stored)"))

    actual = wide.iloc[:, t:].stack(future_stack=True).rename("actual").reset_index()
    actual.columns = ["station_id", "day", "actual"]
    forecasts["day"] = pd.to_datetime(forecasts["target_day"])
    joined = forecasts.merge(actual, on=["station_id", "day"]).dropna(subset=["actual"])
    if joined.empty:
        print("no actuals after the cutoff: no error to report")
    else:
        print({k: round(v, 2) for k, v in score(joined).items()})
    flush()


if __name__ == "__main__":
    main()
