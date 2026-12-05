"""Measure how ridership moved during past planned closures, to check the disruption redistribution rule.

Loads data/closures_history.csv into ClickHouse, lets the `closure_station_impact` view (sql/030_closures.sql)
compare closure days with a same-weekday baseline, then reports per closure:
- drop % at stations served only by the closed line,
- change % at transfer stations and at other-line stations within a radius,
- transfer share = extra entries at neighbors / entries lost on the closed line.
Run: uv run python -m backtest.disruption_impact
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from common import clickhouse, tracing

ROOT = Path(__file__).resolve().parent.parent
CSV_FILE = ROOT / "data" / "closures_history.csv"
SQL_FILE = ROOT / "sql" / "030_closures.sql"
CHART_FILE = ROOT / "backtest" / "disruption_impact.png"
RADII_M = [300, 600, 1000, 1500, 2000]
CHART_CLOSURE = "m14_2023_summer"


def create_objects(client) -> None:
    text = "\n".join(line for line in SQL_FILE.read_text().splitlines() if not line.lstrip().startswith("--"))
    for statement in (s.strip() for s in text.split(";")):
        if statement:
            client.command(statement)


def load_closures(client) -> pd.DataFrame:
    df = pd.read_csv(CSV_FILE, dtype=str)
    df["start_date"] = pd.to_datetime(df["start_date"]).dt.date
    df["end_date"] = pd.to_datetime(df["end_date"]).dt.date
    df["closed_station_ids"] = df["closed_station_ids"].map(lambda s: [int(x) for x in s.split("|")])
    client.command("TRUNCATE TABLE closures_history")
    client.insert_df("closures_history", df)
    return df


def summarize(impact: pd.DataFrame) -> pd.DataFrame:
    """One row per (closure, radius): drop at single-line closed stations, uplift at neighbors, transfer share."""
    rows = []
    for closure_id, g in impact.groupby("closure_id"):
        # Network-wide trend over the same days (holidays, weather): expected values are scaled by it.
        control = g[g.role == "control"]
        trend = control.observed.sum() / control.expected.sum()
        g = g.assign(expected=g.expected * trend)
        single = g[g.role == "closed_single"]
        transfer = g[g.role == "transfer"]
        lost = single.expected.sum() - single.observed.sum()
        lost_transfer = transfer.expected.sum() - transfer.observed.sum()
        for radius in RADII_M:
            nb = g[(g.role == "neighbor") & (g.distance_m <= radius)]
            extra = nb.observed.sum() - nb.expected.sum()
            rows.append({
                "closure_id": closure_id,
                "radius_m": radius,
                "network_trend_pct": 100 * (trend - 1),
                "single_drop_pct": 100 * lost / single.expected.sum() if len(single) else None,
                "transfer_change_pct": 100 * (-lost_transfer) / transfer.expected.sum() if len(transfer) else None,
                "neighbor_change_pct": 100 * extra / nb.expected.sum() if len(nb) else None,
                "n_neighbors": len(nb),
                "lost_single": lost,
                "extra_neighbors": extra,
                "transfer_share": extra / lost if lost > 0 else None,
            })
    return pd.DataFrame(rows)


def draw_chart(client, closures: pd.DataFrame, impact: pd.DataFrame) -> None:
    c = closures.set_index("closure_id").loc[CHART_CLOSURE]
    g = impact[impact.closure_id == CHART_CLOSURE]
    single = g[g.role == "closed_single"].station_id.tolist()
    near = g[(g.role == "neighbor") & (g.distance_m <= 600)].station_id.tolist()
    sql = """
        SELECT day, sumIf(entries, station_id IN {single:Array(UInt32)}) AS closed_line,
               sumIf(entries, station_id IN {near:Array(UInt32)}) AS neighbors
        FROM ridership_daily
        WHERE day BETWEEN {start:Date} - 28 AND {end:Date} + 28
          AND station_id IN arrayConcat({single:Array(UInt32)}, {near:Array(UInt32)})
        GROUP BY day ORDER BY day
    """
    df = client.query_df(sql, parameters={"single": single, "near": near, "start": c.start_date, "end": c.end_date})
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot(df.day, df.closed_line / 1000, label="Stations served only by line 14", color="#c2410c")
    ax.plot(df.day, df.neighbors / 1000, label="Other-line stations within 600 m", color="#2563eb")
    ax.axvspan(pd.Timestamp(c.start_date), pd.Timestamp(c.end_date), color="grey", alpha=0.2, label="Line 14 closed")
    ax.set_ylabel("Daily entries (thousands)")
    ax.set_title("Line 14 full closure, 29 Jul - 11 Aug 2023: daily entries")
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=130)


def main() -> None:
    client = clickhouse.get_client()
    with tracing.span("disruption_impact_study", input={"closures_csv": str(CSV_FILE.name), "radii_m": RADII_M}) as obs:
        create_objects(client)
        closures = load_closures(client)
        impact = client.query_df("SELECT * FROM closure_station_impact")
        summary = summarize(impact)
        draw_chart(client, closures, impact)
        at_600 = summary[summary.radius_m == 600]
        median_share = float(at_600.transfer_share.median())
        by_radius = summary.groupby("radius_m").transfer_share.median().round(3).to_dict()
        pd.set_option("display.width", 200)
        print(summary.round(3).to_string(index=False))
        print("median transfer share by radius:", by_radius)
        if obs is not None:
            obs.update(output={"median_transfer_share_600m": median_share, "median_share_by_radius": by_radius,
                               "closures": len(closures)})
            obs.score_trace(name="disruption_transfer_share_600m", value=median_share)
            obs.score_trace(name="closures_measured", value=float(len(closures)))
            print("langfuse trace:", obs.trace_id)
    tracing.flush()


if __name__ == "__main__":
    main()
