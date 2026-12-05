"""Data for the MissTram app: every rail station of Île-de-France, its daily entries, a Timestral forecast and a backtest.

Sources (IDFM open data, no key): daily validations per station Q3 2025 to Q2 2026, station locations, line traces.
Run from the ahead-of-time-demo environment, which has Timestral:

    uv run --project ~/Projects/ahead-of-time-demo python app/scripts/build_data.py

Writes app/public/data/{stations,lines,summary}.json.
"""

import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path.home() / "Projects" / "ahead-of-time-demo"))
from aot import forecast as F  # noqa: E402

APP = Path(__file__).resolve().parent.parent
RAW = Path.home() / "Projects" / "misstram" / "data" / "raw"
OUT = APP / "public" / "data"
OUT.mkdir(parents=True, exist_ok=True)
H = 14  # days ahead
TEST_FROM = pd.Timestamp("2026-06-17")  # the last 14 days are hidden from the model and scored
VENUES = [  # big venues of the demo
    {"id": "bercy", "name": "Accor Arena", "lat": 48.8386, "lon": 2.3786},
    {"id": "sdf", "name": "Stade de France", "lat": 48.9245, "lon": 2.3602},
    {"id": "pdp", "name": "Parc des Princes", "lat": 48.8414, "lon": 2.2530},
    {"id": "lda", "name": "Paris La Défense Arena", "lat": 48.8957, "lon": 2.2295},
]

# --- daily entries per station ---------------------------------------------------------------------------
frames = []
for f in sorted(RAW.glob("validations-*.csv")):
    d = pd.read_csv(f, sep=";", encoding="utf-8-sig", dtype={"id_zdc": str, "ida": str}).rename(columns={"ida": "id_zdc"})  # Q1 2026 names it ida
    d = d[["jour", "id_zdc", "libelle_arret", "nb_vald"]].dropna(subset=["id_zdc"])
    d["id_zdc"] = d.id_zdc.str.replace(r"\.0$", "", regex=True)  # some quarters write 73596.0
    d["nb_vald"] = pd.to_numeric(d.nb_vald, errors="coerce").fillna(2)  # "Moins de 5" counted as 2
    frames.append(d)
v = pd.concat(frames)
v["jour"] = pd.to_datetime(v.jour)
daily = v.groupby(["id_zdc", "jour"]).nb_vald.sum().unstack("id_zdc")
days = pd.date_range(daily.index.min(), daily.index.max(), freq="D")
daily = daily.reindex(days)
names = v.groupby("id_zdc").libelle_arret.agg(lambda s: s.mode().iat[0])
print(f"{len(v):,} rows, {daily.shape[1]} stations, {days[0].date()} to {days[-1].date()}")

# --- where the stations are, and their lines ----------------------------------------------------------------
lines_geo = json.loads((RAW / "traces.geojson").read_text())
colour = {}
for ft in lines_geo["features"]:
    p = ft["properties"]
    if p.get("colourweb_hexa"):
        colour[p["res_com"]] = "#" + p["colourweb_hexa"]
gares = json.loads((RAW / "gares.geojson").read_text())
where = {}
for ft in gares["features"]:
    p = ft["properties"]
    z = str(p.get("id_ref_zdc") or "")
    if not z:
        continue
    lon, lat = ft["geometry"]["coordinates"][:2]
    w = where.setdefault(z, {"lon": [], "lat": [], "lines": {}, "modes": set(), "name": p.get("nom_zdc") or p.get("nom_gares")})
    w["lon"].append(lon)
    w["lat"].append(lat)
    w["modes"].add(p.get("mode"))
    w["lines"][p.get("res_com")] = {"name": p.get("res_com"), "short": p.get("indice_lig"), "mode": p.get("mode"),
                                     "colour": colour.get(p.get("res_com"), "#888888")}

# --- forecast and backtest each station ----------------------------------------------------------------------
stations, scores = [], []
t0 = time.time()
for z in daily.columns:
    if z not in where:
        continue
    y = daily[z].to_numpy(float)
    if np.nanmean(y) < 50 or np.isnan(y[-60:]).mean() > 0.3:
        continue
    cut = int(np.where(days == TEST_FROM)[0][0])
    test = F.timestral_forecast(y[:cut], H)
    naive = y[cut - 7:cut].tolist() * 2
    actual = y[cut:cut + H]
    ok = ~np.isnan(actual)
    err, nerr = np.nanmean(np.abs(test.median - actual)), np.nanmean(np.abs(np.array(naive[:H]) - actual))
    inside = np.mean((actual[ok] >= test.quantile(0.1)[ok]) & (actual[ok] <= test.quantile(0.9)[ok]))
    ahead = F.timestral_forecast(y, H)
    w = where[z]
    normal = float(np.nanmedian(y[-56:]))
    r = lambda a: [None if not np.isfinite(x) else int(round(x)) for x in a]  # noqa: E731
    stations.append({
        "id": z, "name": str(names.get(z, w["name"])).title(), "lon": round(float(np.mean(w["lon"])), 5), "lat": round(float(np.mean(w["lat"])), 5),
        "modes": sorted(m for m in w["modes"] if m), "lines": sorted(w["lines"].values(), key=lambda l: (l["mode"] or "", l["short"] or "")),
        "normal": int(normal), "history": r(y[-56:]),
        "forecast": {"q10": r(ahead.quantile(0.1)), "q50": r(ahead.median), "q90": r(ahead.quantile(0.9))},
        "test": {"actual": r(actual), "q10": r(test.quantile(0.1)), "q50": r(test.median), "q90": r(test.quantile(0.9)), "naive": r(naive[:H]),
                 "error": round(float(err), 1), "naive_error": round(float(nerr), 1), "inside_80": round(float(inside), 2)},
    })
    scores.append((err, nerr, inside, normal))
print(f"{len(stations)} stations forecast in {time.time() - t0:.0f} s")

e, ne, ins, nor = map(np.array, zip(*scores))
summary = {
    "data": {"rows": int(len(v)), "stations": len(stations), "from": str(days[0].date()), "to": str(days[-1].date()),
             "source": "Île-de-France Mobilités, validations sur le réseau ferré (open data)"},
    "model": F.MODEL_ID, "horizon_days": H,
    "history_dates": [str(d.date()) for d in days[-56:]],
    "forecast_dates": [str(d.date()) for d in pd.date_range(days[-1] + pd.Timedelta(days=1), periods=H)],
    "test_dates": [str(d.date()) for d in pd.date_range(TEST_FROM, periods=H)],
    "test": {"error": round(float(e.sum() / nor.sum()), 4), "naive_error": round(float(ne.sum() / nor.sum()), 4),
             "gain": round(float(1 - e.sum() / ne.sum()), 3), "inside_80": round(float(ins.mean()), 3),
             "stations_better": int((e < ne).sum())},
    "venues": VENUES,
}
(OUT / "stations.json").write_text(json.dumps(stations, ensure_ascii=False, separators=(",", ":")))
(OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))

# --- lines, light: rail only, coordinates rounded ------------------------------------------------------------
feats = []
for ft in lines_geo["features"]:
    p, g = ft["properties"], ft["geometry"]
    if not g:
        continue
    parts = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
    for part in parts:
        pts = [[round(x, 4), round(y, 4)] for x, y in part]
        pts = [pt for i, pt in enumerate(pts) if i == 0 or pt != pts[i - 1]]
        if len(pts) > 1:
            feats.append({"line": p.get("res_com"), "mode": p.get("mode"), "colour": "#" + (p.get("colourweb_hexa") or "888888"), "pts": pts})
(OUT / "lines.json").write_text(json.dumps(feats, separators=(",", ":")))
print(json.dumps(summary["test"]), f"| {len(feats)} line pieces")
