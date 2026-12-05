"""Backtest CLI: Timestral with/without covariates, per-factor ablation and a seasonal-naive baseline.

    uv run python -m backtest.run --start 2026-04-01 --end 2026-06-30 [--stations venues|all|1,2,3]
                                  [--model 28M|209M] [--chunk-days 28] [--no-ablation] [--no-report]

Each chunk of `--chunk-days` is forecast from a context that ends the day before the chunk, so the model
never sees the days it is scored on. Events, holidays and strikes are known in advance; the weather is the
observed weather of the day (archived forecasts do not exist), which flatters the covariate variants a little.
"""
import argparse
import uuid
from datetime import date, timedelta

import numpy as np
import pandas as pd

from backtest.forecasting import forecast_batch
from backtest.metrics import QUANTILE_COLUMNS, SUBSETS, score_table
from common import clickhouse
from common.tracing import flush, get_langfuse, span
from forecast.service import CONTEXT_DAYS, build_tensors, load_forecaster, model_size

FACTORS = {"events": ["event_flag", "event_size"], "weather": ["rain_mm", "temp_max"],
           "holidays": ["bank_holiday", "school_holiday"], "strikes": ["strike_day"]}
# variant name -> covariates removed from the full set (None = no covariates at all, not even day of week)
VARIANTS = {"timestral_full": set(), "timestral_no_covariates": None}
ABLATIONS = {f"timestral_no_{name}": set(cols) for name, cols in FACTORS.items()}

METRICS_DDL = """
CREATE TABLE IF NOT EXISTS backtest_metrics
(
    run_id String, created_at DateTime64(3) DEFAULT now64(3), model_size LowCardinality(String),
    start_day Date, end_day Date, variant LowCardinality(String), subset LowCardinality(String),
    n UInt32, mae Float64, mape Float64, wape Float64, cov80 Float64, cov90 Float64, pinball Float64
)
ENGINE = MergeTree ORDER BY (run_id, variant, subset)
"""


def pick_stations(spec: str, ctx_start: date, start: date, max_stations: int) -> list[int]:
    if spec == "venues":
        sql = "SELECT DISTINCT toUInt32(station_id) AS station_id FROM venue_stations ORDER BY station_id"
        return clickhouse.query_df(sql)["station_id"].tolist()
    if spec == "all":
        sql = ("SELECT station_id FROM ridership_daily WHERE day >= {c:Date} AND day < {s:Date} "
               "GROUP BY station_id HAVING count() > 365 ORDER BY avg(entries) DESC LIMIT {n:UInt32}")
        return clickhouse.query_df(sql, {"c": ctx_start, "s": start, "n": max_stations})["station_id"].tolist()
    return [int(s) for s in spec.split(",")]


def load_inputs(ids: list[int], ctx_start: date, end: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    params = {"stations": ids, "c": ctx_start, "e": end}
    series = clickhouse.query_df(
        "SELECT station_id, day, entries FROM ridership_daily "
        "WHERE station_id IN {stations:Array(UInt32)} AND day >= {c:Date} AND day <= {e:Date}", params)
    covariates = clickhouse.query_df(
        "SELECT toUInt32(station_id) AS station_id, day, event_flag, event_size, rain_mm, temp_max, "
        "bank_holiday, school_holiday, strike_day FROM covariates_daily "
        "WHERE toUInt32(station_id) IN {stations:Array(UInt32)} AND day >= {c:Date} AND day <= {e:Date}", params)
    for frame in (series, covariates):
        frame["day"] = pd.to_datetime(frame["day"])
    return series, covariates


def run_chunk(forecaster, series, covariates, ids, ctx_start, chunk_start, horizon, model) -> dict:
    """Quantiles (B, H, 21) per variant for one chunk."""
    context = series[series["day"] < pd.Timestamp(chunk_start)]
    ctx, known, codes, used = build_tensors(context, covariates, ids, ctx_start, chunk_start, horizon, True)
    out = {}
    for name, dropped in {**VARIANTS, **ABLATIONS}.items():
        info = {"variant": name, "model_size": model_size(model)}
        if dropped is None:
            out[name] = forecast_batch(forecaster, ctx, horizon, None, None, info)
            continue
        keep = [i for i, c in enumerate(used) if c not in dropped]
        out[name] = forecast_batch(forecaster, ctx, horizon, known[:, keep], codes, info)
    return out


def backtest(start: date, end: date, stations: str, model: str, chunk_days: int,
             ablation: bool, max_stations: int) -> pd.DataFrame:
    ctx_start = start - timedelta(days=CONTEXT_DAYS)
    ids = pick_stations(stations, ctx_start, start, max_stations)
    series, covariates = load_inputs(ids, ctx_start, end)
    ids = [i for i in ids if i in set(series["station_id"])]
    print(f"{len(ids)} stations, {start} to {end}, model {model_size(model)}")
    forecaster = load_forecaster(model)
    actual = series.set_index(["station_id", "day"])["entries"]
    flags = covariates.set_index(["station_id", "day"])["event_flag"]
    variants = [v for v in (*VARIANTS, *ABLATIONS) if ablation or v in VARIANTS]
    frames = []
    chunk_start = start
    while chunk_start <= end:
        horizon = min(chunk_days, (end - chunk_start).days + 1)
        quantiles = run_chunk(forecaster, series, covariates, ids, ctx_start, chunk_start, horizon, model)
        days = pd.date_range(chunk_start, periods=horizon)
        for variant in variants:
            q = quantiles[variant]
            for i, sid in enumerate(ids):
                part = pd.DataFrame(q[i], columns=QUANTILE_COLUMNS)
                part.insert(0, "day", days)
                part.insert(0, "station_id", sid)
                part.insert(0, "variant", variant)
                frames.append(part)
        chunk_start += timedelta(days=horizon)
        print(f"  forecast up to {chunk_start - timedelta(days=1)}")
    results = pd.concat(frames, ignore_index=True)
    keys = pd.MultiIndex.from_frame(results[["station_id", "day"]])
    results["actual"] = actual.reindex(keys).to_numpy()
    results["event_day"] = flags.reindex(keys).fillna(0).to_numpy().astype(int)
    # Seasonal naive: same weekday last week, one row per station-day.
    base = results[results["variant"] == "timestral_full"][["station_id", "day", "actual", "event_day"]].copy()
    prev = pd.MultiIndex.from_arrays([base["station_id"], base["day"] - pd.Timedelta(days=7)])
    base["q50"] = actual.reindex(prev).to_numpy()
    base["variant"] = "seasonal_naive"
    results = pd.concat([results, base], ignore_index=True)
    naive = base.set_index(["station_id", "day"])["q50"]
    results["baseline_naive"] = naive.reindex(pd.MultiIndex.from_frame(results[["station_id", "day"]])).to_numpy()
    return results


def store(results: pd.DataFrame, table: pd.DataFrame, run_id: str, model: str, start: date, end: date) -> None:
    rows = results.dropna(subset=["actual"]).rename(columns={"day": "target_day"})
    rows = rows.assign(run_id=run_id, station_id=rows["station_id"].astype("uint32"))
    rows = rows[["run_id", "variant", "station_id", "target_day", "actual", "q10", "q50", "q90",
                 "baseline_naive"]].fillna({"q10": 0, "q90": 0, "baseline_naive": 0})
    rows["target_day"] = rows["target_day"].dt.date
    clickhouse.get_client().command(METRICS_DDL)
    clickhouse.insert_df("backtest_results", rows)
    metrics = table.assign(run_id=run_id, model_size=model_size(model), start_day=start, end_day=end)
    metrics["n"] = metrics["n"].astype("uint32")
    clickhouse.insert_df("backtest_metrics", metrics.fillna(0)[
        ["run_id", "model_size", "start_day", "end_day", "variant", "subset",
         "n", "mae", "mape", "wape", "cov80", "cov90", "pinball"]])


def push_scores(table: pd.DataFrame, trace_id: str | None, run_id: str) -> None:
    client = get_langfuse()
    if client is None or trace_id is None:
        print("Langfuse keys missing: scores not pushed")
        return
    for row in table.itertuples():
        for metric in ("mae", "mape", "wape", "cov80", "cov90", "pinball"):
            value = getattr(row, metric)
            if pd.notna(value):
                client.create_score(trace_id=trace_id, name=f"backtest.{row.variant}.{row.subset}.{metric}",
                                    value=float(value), comment=f"run_id={run_id}, n={row.n}")


def main() -> None:
    p = argparse.ArgumentParser(prog="backtest", description=__doc__.split("\n")[0])
    p.add_argument("--start", required=True, type=date.fromisoformat)
    p.add_argument("--end", required=True, type=date.fromisoformat)
    p.add_argument("--stations", default="venues", help="venues | all | comma-separated station ids")
    p.add_argument("--model", default="28M", help="28M or 209M")
    p.add_argument("--chunk-days", type=int, default=28)
    p.add_argument("--max-stations", type=int, default=100, help="cap for --stations all")
    p.add_argument("--compare-run", help="run_id of an earlier run (other model size) shown as extra columns")
    p.add_argument("--no-ablation", action="store_true")
    p.add_argument("--no-store", action="store_true")
    p.add_argument("--no-report", action="store_true")
    p.add_argument("--out-dir", default="backtest")
    args = p.parse_args()

    run_id = str(uuid.uuid4())
    with span("backtest", input=vars(args)) as obs:
        results = backtest(args.start, args.end, args.stations, args.model, args.chunk_days,
                           not args.no_ablation, args.max_stations)
        table = score_table(results)
        pd.set_option("display.width", 200)
        print(table.round(2).to_string(index=False))
        if not args.no_store:
            store(results, table, run_id, args.model, args.start, args.end)
            push_scores(table, getattr(obs, "trace_id", None), run_id)
        if obs is not None:
            obs.update(output={"run_id": run_id, "scores": table.round(3).to_dict("records")})
    flush()
    print(f"run_id {run_id}")
    if not args.no_report:
        from backtest.report import write_report

        compare, label = None, ""
        if args.compare_run:
            compare = clickhouse.query_df("SELECT variant, subset, mae, wape, cov80, model_size FROM backtest_metrics "
                                          "WHERE run_id = {r:String}", {"r": args.compare_run})
            label = compare["model_size"].iloc[0]
        write_report(results, table, args.out_dir, args.model, args.start, args.end, compare, label)


if __name__ == "__main__":
    main()
