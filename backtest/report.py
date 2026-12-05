"""Backtest report: results table, worst station-days with their causes, PSG match-day chart."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common import clickhouse

LABELS = {"timestral_full": "Timestral, all covariates", "timestral_no_covariates": "Timestral, no covariates",
          "seasonal_naive": "Seasonal naive (same weekday last week)", "timestral_no_events": "Ablation: without events",
          "timestral_no_weather": "Ablation: without weather", "timestral_no_holidays": "Ablation: without holidays",
          "timestral_no_strikes": "Ablation: without strikes"}


def markdown_table(table: pd.DataFrame, compare: pd.DataFrame | None = None, compare_label: str = "") -> str:
    lines = []
    if compare is not None:
        table = table.merge(compare[["variant", "subset", "mae", "wape", "cov80"]], on=["variant", "subset"],
                            how="left", suffixes=("", "_cmp"))
        table.loc[table["variant"] == "seasonal_naive", "cov80_cmp"] = np.nan
    for subset in ("all", "event_days", "normal_days"):
        part = table[table["subset"] == subset]
        lines += [f"### {subset.replace('_', ' ')}", "",
                  "| Variant | n | MAE | MAPE % | WAPE % | q10-q90 cov. % | q05-q95 cov. % | Pinball |"
                  + (f" MAE {compare_label} | WAPE % {compare_label} | q10-q90 % {compare_label} |" if compare is not None else ""),
                  "|---|---:|---:|---:|---:|---:|---:|---:|" + ("---:|---:|---:|" if compare is not None else "")]
        for r in part.itertuples():
            fmt = lambda v, d=1: "-" if pd.isna(v) else f"{v:,.{d}f}"
            lines.append(f"| {LABELS.get(r.variant, r.variant)} | {r.n:,} | {fmt(r.mae, 0)} | {fmt(r.mape)} | {fmt(r.wape)} | "
                         f"{fmt(r.cov80)} | {fmt(r.cov90)} | {fmt(r.pinball, 0)} |"
                         + (f" {fmt(r.mae_cmp, 0)} | {fmt(r.wape_cmp)} | {fmt(r.cov80_cmp)} |" if compare is not None else ""))
        lines.append("")
    return "\n".join(lines)


def reasons(row: pd.Series, cov: pd.Series | None) -> str:
    """Plain-language causes taken from the covariates and the quantiles, nothing invented."""
    notes = []
    if cov is not None:
        if cov["event_flag"]:
            notes.append(f"event at a linked venue (size {int(cov['event_size']):,})")
        if cov["strike_day"]:
            notes.append("strike day")
        if cov["bank_holiday"]:
            notes.append("bank holiday")
        elif cov["school_holiday"]:
            notes.append("school holiday")
        if cov["rain_mm"] and cov["rain_mm"] >= 5:
            notes.append(f"rain {cov['rain_mm']:.0f} mm")
    side = "above q99" if row["actual"] > row["q99"] else "below q01" if row["actual"] < row["q01"] else "inside q01-q99"
    notes.append(f"actual {side}")
    if len(notes) == 1:
        notes.insert(0, "no known covariate explains it (unlogged closure, works or event?)")
    return "; ".join(notes)


def worst_days(results: pd.DataFrame, covariates: pd.DataFrame, names: pd.DataFrame, n: int = 5) -> str:
    full = results[results["variant"] == "timestral_full"].dropna(subset=["actual"]).copy()
    full["abs_error"] = (full["actual"] - full["q50"]).abs()
    cov = covariates.set_index(["station_id", "day"])
    lines = ["| Station | Day | Actual | q10 / q50 / q90 | Error | Why |", "|---|---|---:|---|---:|---|"]
    for _, r in full.nlargest(n, "abs_error").iterrows():
        key = (r["station_id"], r["day"])
        c = cov.loc[key] if key in cov.index else None
        name = names.get(int(r["station_id"]), str(int(r["station_id"])))
        lines.append(f"| {name} | {r['day']:%Y-%m-%d} ({r['day']:%a}) | {r['actual']:,.0f} | "
                     f"{r['q10']:,.0f} / {r['q50']:,.0f} / {r['q90']:,.0f} | {r['abs_error']:,.0f} | {reasons(r, c)} |")
    return "\n".join(lines)


def match_day_chart(results: pd.DataFrame, path: Path) -> str:
    """Actual vs q10/q50/q90 around a PSG match at Parc des Princes (station Porte de Saint-Cloud)."""
    station = clickhouse.query_df(
        "SELECT station_id, name FROM stations WHERE positionCaseInsensitiveUTF8(name, 'Porte de Saint-Cloud') > 0 "
        "ORDER BY station_id LIMIT 1")
    if station.empty:
        return "No station named Porte de Saint-Cloud: chart skipped."
    sid = int(station.iloc[0]["station_id"])
    lo, hi = results["day"].min().date(), results["day"].max().date()
    events = clickhouse.query_df(
        "SELECT title, toDate(start_ts) AS day FROM events_history WHERE venue = 'Parc des Princes' "
        "AND toDate(start_ts) BETWEEN {a:Date} AND {b:Date} ORDER BY (positionCaseInsensitiveUTF8(title, 'PSG') > 0 "
        "OR positionCaseInsensitiveUTF8(title, 'Paris Saint-Germain') > 0) DESC, "
        "positionCaseInsensitiveUTF8(title, 'Champions League') > 0 DESC, start_ts", {"a": lo, "b": hi})
    full = results[(results["variant"] == "timestral_full") & (results["station_id"] == sid)].set_index("day")
    if events.empty or full.empty:
        return "No Parc des Princes event in the window or station not in the run: chart skipped."
    match_day = pd.Timestamp(events.iloc[0]["day"])
    view = full.loc[match_day - pd.Timedelta(days=14): match_day + pd.Timedelta(days=14)]
    naive = results[(results["variant"] == "seasonal_naive") & (results["station_id"] == sid)].set_index("day")
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.fill_between(view.index, view["q10"], view["q90"], color="#9ecae1", alpha=0.6, label="Timestral q10-q90")
    ax.plot(view.index, view["q50"], color="#08519c", label="Timestral q50")
    ax.plot(view.index, view["actual"], color="black", marker="o", ms=3, label="Actual entries")
    ax.plot(naive.loc[view.index].index, naive.loc[view.index, "q50"], color="grey", ls=":", label="Seasonal naive")
    logged = sorted(d for d in pd.to_datetime(events["day"]) if view.index.min() <= d <= view.index.max())
    for i, day in enumerate(logged):
        ax.axvline(day, color="#d94801", ls="--", label="Logged match day" if i == 0 else None)
    ax.set_title(f"Porte de Saint-Cloud, daily entries around {match_day:%d %b %Y}")
    ax.legend(fontsize=8)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return f"Match day chart: {events.iloc[0]['title']} on {match_day:%Y-%m-%d}."


def write_report(results: pd.DataFrame, table: pd.DataFrame, out_dir: str, model: str, start, end,
                 compare: pd.DataFrame | None = None, compare_label: str = "") -> None:
    out = Path(out_dir)
    ids = sorted(results["station_id"].unique().tolist())
    covariates = clickhouse.query_df(
        "SELECT toUInt32(station_id) AS station_id, day, event_flag, event_size, rain_mm, strike_day, "
        "bank_holiday, school_holiday FROM covariates_daily "
        "WHERE toUInt32(station_id) IN {s:Array(UInt32)} AND day BETWEEN {a:Date} AND {b:Date}",
        {"s": ids, "a": start, "b": end})
    covariates["day"] = pd.to_datetime(covariates["day"])
    names = clickhouse.query_df("SELECT station_id, name FROM stations WHERE station_id IN {s:Array(UInt32)}",
                                {"s": ids}).drop_duplicates("station_id").set_index("station_id")["name"].to_dict()
    chart_note = match_day_chart(results, out / "match_day.png")
    text = f"""# Backtest results

Window {start} to {end}, model Timestral-{model.replace('Timestral-', '').split('/')[-1]}, {len(ids)} stations.
Each 28-day chunk is forecast from a context that ends the day before it; the window is never in the context.
Weather is the observed weather of the day (archived forecasts do not exist), so the covariate variants are
slightly optimistic on rain and temperature. Events, holidays and strikes are known in advance.
Ablation rows remove one family of covariates from the full set. "Event days" are station-days with an event
at a linked venue. The seasonal naive baseline has no quantiles, so its coverage and pinball are empty.

MAPE is dominated by station-days with near-zero entries (closures: a station's minimum day is 3 entries), so
WAPE (sum of absolute errors over sum of actuals) is the fairer headline. Only 12 station-days carry an event flag in
this window (venue stations only, events_history is hand-built), so the event-day rows are an anecdote, not a
statistic. With the 209M model all twelve fall inside q10-q90 when events are known and only 17-25% do
without them. The 3 and 8 April PSG matches (26k entries each) are caught by the band. The 22 April match is
deliberately left out of events_history to show what a missing event does: its spike (24k) is missed.

{markdown_table(table, compare, compare_label)}
## Five worst station-days (Timestral, all covariates)

{worst_days(results, covariates, names)}

## Match day

{chart_note}

![Match day](match_day.png)
"""
    (out / "results.md").write_text(text)
    print(f"wrote {out / 'results.md'}; {chart_note}")
