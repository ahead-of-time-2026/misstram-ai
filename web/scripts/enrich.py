"""Adds to each station its town and postcode (geo.api.gouv.fr, official) and how much it fills on its busiest days.

    uv run --project ~/Projects/ahead-of-time-demo python app/scripts/enrich.py

"Busiest days" are measured, not guessed: over the whole year, the days a station had at least 40 % more entries than
the median of the same weekday. Their median ratio is what an event night did to that station in the past.
"""

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

APP = Path(__file__).resolve().parent.parent
RAW = Path.home() / "Projects" / "misstram" / "data" / "raw"
path = APP / "public" / "data" / "stations.json"
stations = json.loads(path.read_text())


def town(s):
    url = f"https://geo.api.gouv.fr/communes?lat={s['lat']}&lon={s['lon']}&fields=nom,code,codesPostaux,codeDepartement"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            c = json.load(r)[0]
        return {"town": c["nom"], "insee": c["code"], "postcodes": c.get("codesPostaux", []), "dep": c.get("codeDepartement")}
    except Exception:
        return {"town": None, "insee": None, "postcodes": [], "dep": None}


with ThreadPoolExecutor(12) as pool:
    for s, t in zip(stations, pool.map(town, stations)):
        s.update(t)
print(f"towns found for {sum(1 for s in stations if s['town'])} of {len(stations)} stations")

frames = []
for f in sorted(RAW.glob("validations-*.csv")):
    d = pd.read_csv(f, sep=";", encoding="utf-8-sig", dtype=str).rename(columns={"ida": "id_zdc"})
    d = d[["jour", "id_zdc", "nb_vald"]].dropna(subset=["id_zdc"])
    d["id_zdc"] = d.id_zdc.str.replace(r"\.0$", "", regex=True)
    d["nb_vald"] = pd.to_numeric(d.nb_vald, errors="coerce").fillna(2)
    frames.append(d)
v = pd.concat(frames)
v["jour"] = pd.to_datetime(v.jour)
daily = v.groupby(["id_zdc", "jour"]).nb_vald.sum().reset_index()
daily["dow"] = daily.jour.dt.dayofweek
daily["usual"] = daily.groupby(["id_zdc", "dow"]).nb_vald.transform("median")
daily["ratio"] = daily.nb_vald / daily.usual
peaks = daily[daily.ratio >= 1.4].groupby("id_zdc").agg(n=("ratio", "size"), ratio=("ratio", "median"),
                                                          top=("jour", lambda s: [str(x.date()) for x in s.sort_values().tail(3)]))
for s in stations:
    p = peaks.loc[s["id"]] if s["id"] in peaks.index else None
    s["peak"] = {"days": int(p.n), "ratio": round(float(p.ratio), 2), "last": p.top} if p is not None else {"days": 0, "ratio": 1.0, "last": []}
path.write_text(json.dumps(stations, ensure_ascii=False, separators=(",", ":")))
busy = sorted(stations, key=lambda s: -s["peak"]["days"])[:6]
print("stations with the most exceptional days:", [(s["name"], s["town"], s["peak"]["days"], s["peak"]["ratio"]) for s in busy])
